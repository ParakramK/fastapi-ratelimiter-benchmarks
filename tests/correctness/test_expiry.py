"""Window expiry, TTL hygiene and key formats."""

from __future__ import annotations

import asyncio
import time

import pytest
from limits import parse
from limits.aio.storage import RedisStorage
from limits.aio.strategies import FixedWindowRateLimiter
from redis.asyncio import ConnectionPool
from redis.asyncio import Redis as AsyncRedis
from slowapi import Limiter

from tests.conftest import (
    CANDIDATES,
    auth_headers,
    product,
    redis_client,
    run_server,
)

pytestmark = pytest.mark.integration
REDIS = "redis://127.0.0.1:6379/0"


def test_sdk_window_expiry_and_ttl():
    from redis_fastapi.ratelimit_backend import RateLimitBackend

    async def go():
        client = AsyncRedis.from_url(REDIS)
        backend = RateLimitBackend(client)
        results = [await backend.hit("expiry:sdk:1", limit=2, window=1) for _ in range(3)]
        assert [r.allowed for r in results] == [True, True, False]
        assert all(r.backend == "increx" for r in results)  # Redis 8.12.2 supports INCREX
        assert 0 < await client.pttl("rf:r:expiry:sdk:1") <= 1000
        await asyncio.sleep(1.15)
        assert await client.exists("rf:r:expiry:sdk:1") == 0
        assert (await backend.hit("expiry:sdk:1", limit=2, window=1)).allowed
        await client.aclose()

    asyncio.run(go())


def test_limits_async_window_expiry_and_ttl():
    async def go():
        pool = ConnectionPool.from_url(REDIS, max_connections=10)
        storage = RedisStorage(REDIS, implementation="redispy", connection_pool=pool)
        limiter = FixedWindowRateLimiter(storage)
        item = parse("2/second")
        results = [await limiter.hit(item, "s", "expiry") for _ in range(3)]
        assert results == [True, True, False]
        assert 0 < await AsyncRedis(connection_pool=pool).pttl("LIMITS:LIMITER/s/expiry/2/1/second") <= 1000
        await asyncio.sleep(1.15)
        assert (await limiter.hit(item, "s", "expiry")) is True

    asyncio.run(go())


def test_slowapi_engine_window_expiry_and_ttl():
    limiter = Limiter(key_func=lambda: "x", storage_uri=REDIS, strategy="fixed-window")
    item = parse("2/second")
    assert [limiter.limiter.hit(item, "expiry", "s") for _ in range(3)] == [True, True, False]
    r = redis_client()
    try:
        key = "LIMITS:LIMITER/expiry/s/2/1/second"
        assert 0 < r.pttl(key) <= 1000
        time.sleep(1.15)
        assert limiter.limiter.hit(item, "expiry", "s") is True
    finally:
        r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_http_dual_keys_are_independent_and_expire(cand):
    ip, user = "10.9.0.1", 40
    with run_server(cand, "dual") as base:
        from tests.conftest import aburst

        assert asyncio.run(aburst(base, [product(ip, user=user)])) == [200]
        r = redis_client()
        try:
            keys = [k.decode() for k in r.keys("*")]
            assert len(keys) == 2, keys
            ip_keys = [k for k in keys if ip in k]
            user_keys = [k for k in keys if f"u:{user}" in k or f"/{user}/" in k]
            assert len(ip_keys) == 1 and len(user_keys) == 1 and ip_keys != user_keys
            for k in keys:
                assert 0 < r.ttl(k) <= 60, (k, r.ttl(k))
                assert 0 < r.pttl(k) <= 60_000, (k, r.pttl(k))
            ttl1 = r.ttl(keys[0])
            time.sleep(1.2)
            ttl2 = r.ttl(keys[0])
            assert ttl2 <= ttl1
        finally:
            r.close()
