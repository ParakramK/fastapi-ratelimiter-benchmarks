"""Candidate C: limits 5.8.0 used directly through its async API.

Thin FastAPI dependency around limits.aio FixedWindowRateLimiter + async Redis
storage (redis-py bridge, shared explicit pool). Multiple rules are evaluated
sequentially, matching SlowAPI's semantics.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from limits import parse
from limits.aio.storage import RedisStorage
from limits.aio.strategies import FixedWindowRateLimiter
from redis.asyncio import ConnectionPool

from app.candidates.policy import KeyFunc, rules_for
from app.common.auth import client_ip, user_identity
from app.config import get_settings
from app.routers import build_router


def _key_func(identity: str) -> KeyFunc:
    return client_ip if identity == "ip" else user_identity


def apply(app: FastAPI) -> APIRouter:
    s = get_settings()
    if s.rate_mode == "off":
        return build_router()

    pool = ConnectionPool.from_url(
        s.redis_url,
        max_connections=s.redis_max_connections,
        socket_timeout=s.redis_socket_timeout,
        socket_connect_timeout=s.redis_socket_connect_timeout,
    )
    storage = RedisStorage(
        s.redis_url,
        implementation="redispy",
        connection_pool=pool,
        key_prefix="LIMITS",
    )
    limiter = FixedWindowRateLimiter(storage)

    def dependency(key: str) -> list[Depends]:
        rules = [
            (parse(r.rate), _key_func(r.identity), r.scope)
            for r in rules_for(s.rate_mode, key)
        ]

        async def check(request: Request) -> None:
            for item, key_func, scope in rules:
                try:
                    allowed = await limiter.hit(item, scope, key_func(request))
                except Exception:
                    # limits raises storage errors; the integration picks the policy.
                    if s.fail_closed:
                        raise HTTPException(status_code=429, detail="Too Many Requests")
                    continue
                if not allowed:
                    raise HTTPException(status_code=429, detail="Too Many Requests")

        return [Depends(check)]

    return build_router(dependencies=dependency)
