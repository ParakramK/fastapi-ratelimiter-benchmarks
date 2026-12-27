"""429 headers and Retry-After per candidate (default configuration)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from tests.conftest import CANDIDATES, aburst, auth_headers, product, run_server

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("cand", CANDIDATES)
def test_429_response_and_headers(cand):
    ip = "10.6.0.1"
    headers = {"X-Forwarded-For": ip, **auth_headers(1)}
    with run_server(cand, "user") as base:
        codes = asyncio.run(aburst(base, [product(ip, user=1)] * 102))
        assert sorted(set(codes)) == [200, 429]
        r = httpx.get(f"{base}/products?page_size=1", headers=headers, timeout=10)
        assert r.status_code == 429
        if cand == "redis_sdk":
            # SDK emits RateLimit headers + Retry-After by default
            assert r.headers.get("retry-after", "").isdigit()
            assert 1 <= int(r.headers["retry-after"]) <= 60
            assert r.headers["x-ratelimit-limit"] == "100"
            assert r.headers["x-ratelimit-remaining"] == "0"
        else:
            # SlowAPI defaults to headers_enabled=False; limits direct has no header layer
            assert "retry-after" not in r.headers
            assert "x-ratelimit-limit" not in r.headers
        assert "application/json" in r.headers["content-type"]
