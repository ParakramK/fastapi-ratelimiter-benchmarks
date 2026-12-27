"""Validation-phase correctness: tenants, API keys, multi-key OTP and budgets.

Deterministic tests against real Uvicorn workers, Redis, and Postgres. They
check server-verified identities, independent counters, exact concurrency
quotas, provider-call accounting, and fail-closed OTP behaviour.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from tests.conftest import (
    CANDIDATES,
    aburst,
    assert_statuses,
    auth_headers,
    product,
    redis_client,
    run_server,
)

pytestmark = pytest.mark.integration
DEAD_REDIS = "redis://127.0.0.1:16399/0"


def _flush_redis() -> None:
    r = redis_client()
    try:
        r.flushdb()
    finally:
        r.close()


def _provider_calls(metrics_dir: Path) -> int:
    total = 0
    for f in sorted(metrics_dir.glob("app-*.json")):
        total += int(json.loads(f.read_text()).get("otp_provider_calls", 0))
    return total


def _otp(ip: str, user: int | None, phone: str):
    headers = {"X-Forwarded-For": ip}
    if user is not None:
        headers.update(auth_headers(user))
    return ("POST", f"/otp/request?phone={phone}", headers, None)


@pytest.mark.parametrize("cand", CANDIDATES)
def test_ip_tenant_rules_are_shared_and_independent(cand):
    with run_server(cand, "ip_tenant") as base:
        # users 1..3 share tenant 1; separate IPs, each under user/IP quota.
        specs = []
        for u, ip in ((1, "10.60.0.1"), (2, "10.60.0.2"), (3, "10.60.0.3")):
            specs += [
                ("GET", "/dashboard", {"X-Forwarded-For": ip, **auth_headers(u)}, None)
            ] * 70
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 200, 10)
        # same tenant, fresh IP: tenant quota (200) still binds
        codes = asyncio.run(
            aburst(
                base,
                [("GET", "/dashboard", {"X-Forwarded-For": "10.60.0.4", **auth_headers(4)}, None)],
            )
        )
        assert codes == [429]
        # different tenant (user 51 -> tenant 2) on an already-used IP passes
        codes = asyncio.run(
            aburst(
                base,
                [("GET", "/dashboard", {"X-Forwarded-For": "10.60.0.1", **auth_headers(51)}, None)],
            )
        )
        assert codes == [200]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_user_tenant_rules_are_shared_and_independent(cand):
    with run_server(cand, "user_tenant") as base:
        specs = []
        for u, ip in ((1, "10.61.0.1"), (2, "10.61.0.2"), (3, "10.61.0.3")):
            specs += [
                ("GET", "/dashboard", {"X-Forwarded-For": ip, **auth_headers(u)}, None)
            ] * 70
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 200, 10)
        # another tenant has an independent tenant bucket
        codes = asyncio.run(
            aburst(
                base,
                [("GET", "/dashboard", {"X-Forwarded-For": "10.61.0.4", **auth_headers(51)}, None)],
            )
        )
        assert codes == [200]
        # user 1 still has 30 units of its own 100/min user quota; tenant is full,
        # so changing user/tenant spoof headers cannot bypass the signed tenant.
        h = {"X-Forwarded-For": "10.61.0.5", **auth_headers(1), "X-Tenant-Id": "2", "X-User-Id": "51"}
        codes = asyncio.run(aburst(base, [("GET", "/dashboard", h, None)]))
        assert codes == [429]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_api_key_shared_across_users_and_independent_keys(cand):
    with run_server(cand, "api_key") as base:
        # users 1 and 2 map to API key 1; separate IPs.
        specs = []
        for u, ip in ((1, "10.62.0.1"), (2, "10.62.0.2")):
            specs += [
                ("GET", "/dashboard", {"X-Forwarded-For": ip, **auth_headers(u)}, None)
            ] * 60
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 100, 20)
        # spoofed header is ignored: user 2 is still on key 1
        h = {"X-Forwarded-For": "10.62.0.3", **auth_headers(2), "X-Api-Key": "2"}
        assert asyncio.run(aburst(base, [("GET", "/dashboard", h, None)])) == [429]
        # user 11 -> API key 2 has its own quota
        h2 = {"X-Forwarded-For": "10.62.0.1", **auth_headers(11)}
        assert asyncio.run(aburst(base, [("GET", "/dashboard", h2, None)] * 5)) == [200] * 5
        # anonymous requests use a per-IP bucket, distinct from key buckets
        assert (
            asyncio.run(
                aburst(
                    base,
                    [("GET", "/products?page_size=1", {"X-Forwarded-For": "10.62.0.9"}, None)],
                )
            )
            == [200]
        )


@pytest.mark.parametrize("cand", CANDIDATES)
def test_otp_limits_provider_calls_and_non_atomic_multi_key(cand, tmp_path: Path):
    env = {"METRICS_DIR": str(tmp_path)}
    with run_server(cand, "otp", env=env) as base:
        # (a) destination limit: 25 distinct IP/account identities, one phone.
        phone_a = "%2B15550000001"
        specs = [_otp(f"10.63.0.{i + 1}", i + 1, phone_a) for i in range(25)]
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 20, 5)
        # fresh destination from the same account/IP is not blocked by the
        # exhausted destination counter
        codes = asyncio.run(aburst(base, [_otp("10.63.0.1", 1, "%2B15550000002")]))
        assert codes == [200]
        expected_calls = 21

        # (b) per-IP quota: 305 requests, 4 accounts stay under 100 each and
        # 100 destinations stay under 20 each, so only the IP quota binds.
        _flush_redis()
        specs = [
            _otp("10.63.1.1", (i % 4) + 1, f"%2B1555{1000000 + (i % 100)}")
            for i in range(305)
        ]
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 300, 5)
        expected_calls += 300

        # (c) per-account quota: 105 distinct destinations from one account.
        _flush_redis()
        specs = [
            _otp(f"10.63.2.{i % 200 + 1}", 1, f"%2B1555{2000000 + i}")
            for i in range(105)
        ]
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 100, 5)
        expected_calls += 100

        # (d) global spending budget: 1001 unique IP/account/destination
        # triples so only the 1000/min global counter binds (concurrency exact).
        _flush_redis()
        specs = [
            _otp(
                f"10.64.{i // 250}.{(i % 250) + 1}",
                i + 1,
                f"%2B1555{300000000 + i}",
            )
            for i in range(1001)
        ]
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 1000, 1)
        expected_calls += 1000

        # (e) failed destination check still consumes the earlier IP counter
        # (rules are separate non-atomic Redis calls) and rejected requests do
        # not call the provider.
        _flush_redis()
        specs = [_otp("10.63.3.1", 1, "%2B15550000003")] * 21
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 20, 1)
        expected_calls += 20
        r = redis_client()
        try:
            ip_keys = [k for k in r.keys("*") if b"10.63.3.1" in k]
            assert len(ip_keys) == 1, ip_keys
            assert int(r.get(ip_keys[0])) == 21
            dest_keys = [
                k
                for k in r.keys("*")
                if b"15550000003" in k or b"%2B15550000003" in k
            ]
            assert dest_keys, "destination counter key not found"
            assert int(r.get(dest_keys[0])) == (20 if cand == "redis_sdk" else 21)
        finally:
            r.close()
    # provider calls counted in the worker process == accepted OTP responses
    assert _provider_calls(tmp_path) == expected_calls


@pytest.mark.parametrize("cand", CANDIDATES)
def test_otp_fails_closed_without_provider_call_when_redis_down(cand, tmp_path: Path):
    env = {
        "REDIS_URL": DEAD_REDIS,
        "REDIS_SOCKET_TIMEOUT": "0.3",
        "REDIS_SOCKET_CONNECT_TIMEOUT": "0.3",
        # global fail mode is open: OTP rules must still fail closed
        "RATE_FAIL_MODE": "open",
        "METRICS_DIR": str(tmp_path),
    }
    with run_server(cand, "otp", env=env) as base:
        r = httpx.post(
            f"{base}/otp/request?phone=%2B15550000009",
            headers={"X-Forwarded-For": "10.65.0.1", **auth_headers(1)},
            timeout=10,
        )
        # SDK and direct limits return their fail-closed 429; SlowAPI has no
        # native fail-closed status and raises 500 before the handler runs.
        assert r.status_code == (500 if cand == "slowapi" else 429), (cand, r.status_code)
    assert _provider_calls(tmp_path) == 0


def test_retry_after_is_sensible_and_non_increasing():
    ip = "10.66.0.1"
    h = {"X-Forwarded-For": ip, **auth_headers(1)}
    with run_server("redis_sdk", "user") as base:
        codes = asyncio.run(aburst(base, [product(ip, user=1)] * 100))
        assert codes == [200] * 100
        r1 = httpx.get(f"{base}/products?page_size=1", headers=h, timeout=10)
        assert r1.status_code == 429
        ra1 = int(r1.headers["retry-after"])
        assert 1 <= ra1 <= 60
        assert r1.headers["x-ratelimit-limit"] == "100"
        assert r1.headers["x-ratelimit-remaining"] == "0"
        assert r1.headers.get("x-ratelimit-reset")
        time.sleep(1.2)
        r2 = httpx.get(f"{base}/products?page_size=1", headers=h, timeout=10)
        assert r2.status_code == 429
        ra2 = int(r2.headers["retry-after"])
        assert 1 <= ra2 <= ra1 <= 60
