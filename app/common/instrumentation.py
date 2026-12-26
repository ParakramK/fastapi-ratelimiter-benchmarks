"""Lightweight out-of-band sampler: event-loop lag and DB pool usage.

Writes one JSON file per process every second into METRICS_DIR; no per-request
work is added to the measured path.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

_INTERVAL = 0.05


class _Sampler:
    def __init__(self, engine: object, directory: Path) -> None:
        self.engine = engine
        self.directory = directory
        self.lags: list[float] = []
        self.max_checkedout = 0
        self.max_overflow = 0
        self.pool_size = 0
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self._task = asyncio.create_task(self._run(), name="bench-sampler")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task

    async def _run(self) -> None:
        path = self.directory / f"app-{os.getpid()}.json"
        n = 0
        while not self._stop.is_set():
            t0 = time.perf_counter()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=_INTERVAL)
            except asyncio.TimeoutError:
                pass
            if self._stop.is_set():
                break
            self.lags.append(max(0.0, (time.perf_counter() - t0 - _INTERVAL) * 1000.0))
            self._sample_pool()
            n += 1
            if n % 20 == 0:
                _write(path, self._snapshot())

    def _sample_pool(self) -> None:
        try:
            pool = self.engine.sync_engine.pool  # type: ignore[attr-defined]
            self.pool_size = pool.size()
            self.max_checkedout = max(self.max_checkedout, pool.checkedout())
            self.max_overflow = max(self.max_overflow, pool.overflow())
        except Exception:
            pass

    def _snapshot(self) -> dict[str, object]:
        lags = sorted(self.lags)
        if not lags:
            stats = {"samples": 0, "mean": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
        else:
            def pct(p: float) -> float:
                return round(lags[min(len(lags) - 1, int(p * len(lags)))], 3)

            stats = {
                "samples": len(lags),
                "mean": round(sum(lags) / len(lags), 3),
                "p95": pct(0.95),
                "p99": pct(0.99),
                "max": round(lags[-1], 3),
            }
        return {
            "pid": os.getpid(),
            "loop_lag_ms": stats,
            "db_pool": {
                "pool_size": self.pool_size,
                "max_checkedout": self.max_checkedout,
                "max_overflow": self.max_overflow,
            },
        }


def _write(path: Path, payload: dict[str, object]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, path)


def start_sampler(engine: object, directory: str) -> _Sampler | None:
    if not directory:
        return None
    sampler = _Sampler(engine, Path(directory))
    sampler.start()
    return sampler
