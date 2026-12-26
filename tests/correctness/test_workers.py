"""Multi-worker consistency: one Uvicorn worker, two, and four."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from tests.conftest import CANDIDATES, aburst, assert_statuses, product, run_server

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("workers", [1, 2, 4])
@pytest.mark.parametrize("cand", CANDIDATES)
def test_shared_redis_counter_across_workers(cand, workers, tmp_path: Path):
    ip = "10.5.0.1"
    env = {"METRICS_DIR": str(tmp_path)}
    with run_server(cand, "ip", workers=workers, env=env) as base:
        codes = asyncio.run(aburst(base, [product(ip)] * 305))
        assert_statuses(codes, 300, 5)
        # observe every worker through its out-of-band sampler file
        deadline = time.monotonic() + 4
        files: list[Path] = []
        while time.monotonic() < deadline:
            files = sorted(tmp_path.glob("app-*.json"))
            if len(files) == workers:
                break
            time.sleep(0.25)
        assert len(files) == workers, [f.name for f in files]
        pids = set()
        for f in files:
            data = json.loads(f.read_text())
            pids.add(data["pid"])
            assert data["loop_lag_ms"]["samples"] > 0
            assert data["db_pool"]["pool_size"] >= 0
        assert len(pids) == workers
