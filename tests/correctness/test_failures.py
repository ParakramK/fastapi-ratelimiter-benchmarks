"""Failure behaviour: unreachable Redis, timeouts, restart, pool exhaustion."""

from __future__ import annotations

import asyncio
import subprocess
import time

import httpx
import pytest

from tests.conftest import (
    CANDIDATES,
    aburst,
    assert_statuses,
    product,
    redis_client,
    run_server,
)

pytestmark = pytest.mark.integration


def _docker(*args: str, check: bool = True) -> None:
    subprocess.run(["docker", *args], check=check, capture_output=True, text=True)


def _wait_redis_up(timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    r = redis_client()
    try:
        while time.monotonic() < deadline:
            try:
                if r.ping():
                    return
            except Exception:
                time.sleep(0.2)
        raise TimeoutError("redis did not come back")
    finally:
        r.close()


def _one(base: str, *, ip: str = "10.8.0.1", timeout: float = 15.0) -> tuple[int, float, dict[str, str]]:
    t0 = time.perf_counter()
    r = httpx.get(
        f"{base}/products?page_size=1",
        headers={"X-Forwarded-For": ip},
        timeout=timeout,
    )
    return r.status_code, time.perf_counter() - t0, dict(r.headers)


DEAD_REDIS = "redis://127.0.0.1:16399/0"
DEAD_ENV = {
    "REDIS_URL": DEAD_REDIS,
    "REDIS_SOCKET_TIMEOUT": "0.3",
    "REDIS_SOCKET_CONNECT_TIMEOUT": "0.3",
}


def test_fail_open_when_redis_unreachable():
    for cand in ("redis_sdk", "limits_direct"):
        with run_server(cand, "ip", env=DEAD_ENV | {"RATE_FAIL_MODE": "open"}) as base:
            code, _, _ = _one(base)
            assert code == 200, (cand, code)
    # SlowAPI swallow_errors=True still 500s when decorating routes: the wrapper
    # reads request.state.view_rate_limit, which hit() never set after failing.
    with run_server(
        "slowapi", "ip", env=DEAD_ENV | {"SLOWAPI_SWALLOW_ERRORS": "1"}
    ) as base:
        code, _, _ = _one(base)
        assert code == 500


def test_fail_closed_when_redis_unreachable():
    for cand in ("redis_sdk", "limits_direct"):
        with run_server(cand, "ip", env=DEAD_ENV | {"RATE_FAIL_MODE": "closed"}) as base:
            code, _, hdrs = _one(base)
            assert code == 429, (cand, code)
            if cand == "redis_sdk":
                assert "retry-after" in hdrs  # SDK builds a full degraded 429
    # SlowAPI has no native fail-closed 429: default raises the storage error as 500
    with run_server("slowapi", "ip", env=DEAD_ENV) as base:
        code, _, _ = _one(base)
        assert code == 500


def test_redis_timeout_behaviour_during_pause():
    env = {"REDIS_SOCKET_TIMEOUT": "0.3", "REDIS_SOCKET_CONNECT_TIMEOUT": "0.3"}
    try:
        for cand in ("redis_sdk", "limits_direct"):
            with run_server(cand, "ip", env=env | {"RATE_FAIL_MODE": "open"}) as base:
                assert _one(base)[0] == 200  # warm the pool
                _docker("pause", "bench-redis")
                try:
                    code, elapsed, _ = _one(base, ip="10.8.0.2")
                    assert code == 200 and elapsed >= 0.25, (cand, code, elapsed)
                finally:
                    _docker("unpause", "bench-redis")
            with run_server(cand, "ip", env=env | {"RATE_FAIL_MODE": "closed"}) as base:
                assert _one(base)[0] == 200
                _docker("pause", "bench-redis")
                try:
                    code, elapsed, _ = _one(base, ip="10.8.0.3")
                    assert code == 429 and elapsed >= 0.25, (cand, code, elapsed)
                finally:
                    _docker("unpause", "bench-redis")
        with run_server("slowapi", "ip", env=env) as base:
            assert _one(base)[0] == 200
            _docker("pause", "bench-redis")
            try:
                code, elapsed, _ = _one(base, ip="10.8.0.4")
                assert code == 500 and elapsed >= 0.25, (code, elapsed)
            finally:
                _docker("unpause", "bench-redis")
        with run_server("slowapi", "ip", env=env | {"SLOWAPI_SWALLOW_ERRORS": "1"}) as base:
            assert _one(base)[0] == 200
            _docker("pause", "bench-redis")
            try:
                code, elapsed, _ = _one(base, ip="10.8.0.5")
                assert code == 500 and elapsed >= 0.25, (code, elapsed)
            finally:
                _docker("unpause", "bench-redis")
    finally:
        _docker("unpause", "bench-redis", check=False)


@pytest.mark.parametrize("cand", CANDIDATES)
def test_redis_restart_reconnects_and_shares_counters(cand):
    from tests.conftest import auth_headers

    ip = "10.8.1.1"
    env = {"REDIS_SOCKET_TIMEOUT": "1.0", "REDIS_SOCKET_CONNECT_TIMEOUT": "1.0"}
    with run_server(cand, "ip", env=env) as base:
        assert _one(base, ip=ip)[0] == 200
        _docker("restart", "bench-redis")
        _wait_redis_up()
        # let the pool observe the restart; tolerate one transient error/429
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if _one(base, ip="10.8.1.2")[0] in (200, 500):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        time.sleep(0.3)
        r = redis_client()
        r.flushdb()
        r.close()
        specs = [product(ip)] * 305
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 300, 5)


@pytest.mark.parametrize("cand", ["redis_sdk", "limits_direct"])
def test_redis_pool_exhaustion_fails_open_by_default(cand):
    # 60 concurrent callers against a 5-connection pool: excess callers hit
    # MaxConnectionsError (not a timeout) and fail open, so quota enforcement is
    # incomplete while the pool is saturated with more in-flight requests than
    # connections. SlowAPI is synchronous per worker and never has >1 in flight.
    env = {"REDIS_MAX_CONNECTIONS": "5", "RATE_FAIL_MODE": "open", "DB_POOL_SIZE": "60", "DB_MAX_OVERFLOW": "20"}
    with run_server(cand, "ip", env=env) as base:
        first = asyncio.run(aburst(base, [product("10.8.2.1")] * 60))
        assert first == [200] * 60
        second = asyncio.run(aburst(base, [product("10.8.2.1")] * 305))
        # 60 + 305 = 365 requests normally give 300 allowed / 65 rejected; with
        # pool exhaustion, calls that never reached Redis were allowed uncounted.
        assert len(second) == 305 and second.count(429) < 65, second.count(429)
