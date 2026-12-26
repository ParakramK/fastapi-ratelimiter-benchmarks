"""Candidate A: fastapi-redis-sdk 0.10.0 (minimum integration glue only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from redis_fastapi import FastAPIRedis, rate_limit

from app.candidates.policy import Rule, rules_for
from app.common.auth import client_ip, user_identity
from app.config import get_settings
from app.routers import ROUTE_KEYS, build_router


def _identifier(identity: str):
    return client_ip if identity == "ip" else user_identity


def apply(app: FastAPI) -> APIRouter:
    s = get_settings()
    if s.rate_mode == "off":
        return build_router()

    def dependency(rule: Rule) -> Depends:
        return Depends(
            rate_limit(
                rule.rate,
                scope=rule.scope,
                identifier=_identifier(rule.identity),
                fail_closed=s.fail_closed,
            )
        )

    builder = FastAPIRedis(app).lifespan()
    # Global IP modes use the SDK's app-wide limiter (middleware).
    # minimal / ip: one global IP counter; dual: global IP + per-route user.
    # user mode must run after auth, so it uses shared-scope route dependencies.
    if s.rate_mode in ("minimal", "ip", "dual"):
        first = rules_for(s.rate_mode, ROUTE_KEYS[0])[0]
        builder.rate_limiting(
            global_rate=first.rate,
            scope=first.scope,
            identifier=_identifier(first.identity),
            fail_closed=s.fail_closed,
        )
        if s.rate_mode in ("minimal", "ip"):
            return build_router()
    else:
        builder.rate_limiting()

    def dependencies(key: str) -> list[Depends]:
        rules = rules_for(s.rate_mode, key)
        if s.rate_mode == "dual":
            rules = [r for r in rules if r.identity == "user"]
        return [dependency(rule) for rule in rules]

    return build_router(dependencies=dependencies)
