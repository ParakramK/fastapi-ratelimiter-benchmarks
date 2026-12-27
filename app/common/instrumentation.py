"""Lightweight out-of-band sampler: event-loop lag, DB and Redis pools.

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
    def __init__(self, engine: object, directory: Path, app: object | None = None) -> None:
        self.engine = engine
        self.directory = directory
        self.app = app
        self.lags: list[float] = []
        self.max_checkedout = 0
        self.max_overflow = 0
        self.pool_size = 0
        self.redis_max = 0
        self.redis_max_in_use = 0
        self.redis_connections = 0
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self._task = asyncio.create_task(self._run(), name="bench-sampler")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task
        _write(self.directory / f"app-{os.getpid()}.json", self._snapshot())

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
            self._sample_redis_pool()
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

    def _redis_pool(self):
        state = getattr(self.app, "state", None)
        if state is None:
            return None
        getter = getattr(state, "redis_pool_getter", None)
        if callable(getter):
            try:
                return getter()
            except Exception:
                return None
        return getattr(state, "redis_pool", None)

    def _sample_redis_pool(self) -> None:
        pool = self._redis_pool()
        if pool is None:
            return
        try:
            self.redis_max = max(self.redis_max, int(getattr(pool, "max_connections", 0) or 0))
            in_use = len(getattr(pool, "_in_use_connections", ()) or ())
            available = len(getattr(pool, "_available_connections", ()) or ())
            self.redis_max_in_use = max(self.redis_max_in_use, in_use)
            self.redis_connections = max(self.redis_connections, in_use + available)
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
        try:
            from app.common.otp_provider import stats as otp_stats

            provider_calls = otp_stats()["calls"]
        except Exception:
            provider_calls = 0
        return {
            "pid": os.getpid(),
            "loop_lag_ms": stats,
            "db_pool": {
                "pool_size": self.pool_size,
                "max_checkedout": self.max_checkedout,
                "max_overflow": self.max_overflow,
            },
            "redis_pool": {
                "max_connections": self.redis_max,
                "max_in_use": self.redis_max_in_use,
                "peak_connections": self.redis_connections,
                "utilization": round(self.redis_max_in_use / self.redis_max, 4)
                if self.redis_max
                else 0.0,
                "peak_utilization": round(self.redis_connections / self.redis_max, 4)
                if self.redis_max
                else 0.0,
            },
            "otp_provider_calls": provider_calls,
        }


def _write(path: Path, payload: dict[str, object]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    os.replace(tmp, path)


def start_sampler(engine: object, directory: str, app: object | None = None) -> _Sampler | None:
    if not directory:
        return None
    sampler = _Sampler(engine, Path(directory), app)
    sampler.start()
    return sampler
