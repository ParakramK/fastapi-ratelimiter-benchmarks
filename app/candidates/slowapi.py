"""Candidate B: SlowAPI 0.1.10 with limits 5.8.0 (fixed-window, Redis)."""

from __future__ import annotations

import redis
from fastapi import APIRouter, FastAPI
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.candidates.policy import KeyFunc, key_func, rules_for
from app.common.auth import client_ip
from app.config import get_settings
from app.routers import Handler, build_router


def _key_func(identity: str) -> KeyFunc:
    return key_func(identity)


def apply(app: FastAPI) -> APIRouter:
    s = get_settings()
    if s.rate_mode == "off":
        return build_router()

    # limits 5.8.0 (sync RedisStorage) accepts an explicit connection pool here.
    pool = redis.ConnectionPool.from_url(
        s.redis_url,
        max_connections=s.redis_max_connections,
        socket_timeout=s.redis_socket_timeout,
        socket_connect_timeout=s.redis_socket_connect_timeout,
    )
    app.state.redis_pool = pool
    limiter = Limiter(
        key_func=client_ip,
        storage_uri=s.redis_url,
        storage_options={"connection_pool": pool},
        strategy="fixed-window",
        headers_enabled=False,
        swallow_errors=s.slowapi_swallow_errors,
        key_style="url",
    )
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # SlowAPI's middleware finds route handlers by walking app.routes; FastAPI
    # 0.168 wraps include_router() routes in an opaque _IncludedRouter, so the
    # middleware skips every route. shared_limit() decorators avoid that path and
    # give identical global semantics (one counter per shared scope).
    def wrap(key: str, handler: Handler) -> Handler:
        # SlowAPI evaluates _route_limits in registration order, matching the
        # rule order used by the other candidates (IP/account/destination/budget).
        for rule in rules_for(s.rate_mode, key):
            handler = limiter.shared_limit(
                rule.rate,
                scope=rule.scope,
                key_func=_key_func(rule.identity),
            )(handler)
        return handler

    return build_router(wrap=wrap)
