"""Candidate A: fastapi-redis-sdk 0.10.0 (minimum integration glue only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from redis_fastapi import FastAPIRedis, rate_limit

from app.candidates.policy import Rule, key_func, rules_for
from app.config import get_settings
from app.routers import ROUTE_KEYS, build_router

# Modes whose first rule is a global IP rule and run in SDK middleware.
_GLOBAL_MODES = ("minimal", "ip", "dual", "ip_tenant")


def apply(app: FastAPI) -> APIRouter:
    s = get_settings()
    if s.rate_mode == "off":
        return build_router()

    def dependency(rule: Rule) -> Depends:
        return Depends(
            rate_limit(
                rule.rate,
                scope=rule.scope,
                identifier=key_func(rule.identity),
                fail_closed=rule.fail_closed or s.fail_closed,
            )
        )

    app.state.redis_pool_getter = lambda: getattr(
        getattr(app.state, "_redis", None), "async_pool", None
    )
    builder = FastAPIRedis(app).lifespan()
    # Global IP modes use the SDK's app-wide limiter (middleware).
    # minimal / ip: one global IP counter; dual / ip_tenant: global IP + route deps.
    # Other modes must run after auth, so they use shared-scope route dependencies.
    if s.rate_mode in _GLOBAL_MODES:
        first = rules_for(s.rate_mode, ROUTE_KEYS[0])[0]
        builder.rate_limiting(
            global_rate=first.rate,
            scope=first.scope,
            identifier=key_func(first.identity),
            fail_closed=first.fail_closed or s.fail_closed,
        )
        if s.rate_mode in ("minimal", "ip"):
            return build_router()
    else:
        builder.rate_limiting()

    def dependencies(key: str) -> list[Depends]:
        rules = rules_for(s.rate_mode, key)
        if s.rate_mode in _GLOBAL_MODES:
            rules = rules[1:]
        return [dependency(rule) for rule in rules]

    return build_router(dependencies=dependencies)
