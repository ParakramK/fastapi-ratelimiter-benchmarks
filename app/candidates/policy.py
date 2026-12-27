"""Per-endpoint rules shared by all candidates (same limits, identities, scopes)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.common.auth import (
    account_identity,
    api_key_identity,
    client_ip,
    destination_identity,
    global_identity,
    tenant_identity,
    user_identity,
)

IP_LIMIT = "300/minute"
USER_LIMIT = "100/minute"
HIGH_LIMIT = "1000000/minute"
TENANT_LIMIT = "200/minute"
API_KEY_LIMIT = "100/minute"

# OTP rules are spending-sensitive: fail closed on Redis errors.
OTP_IP_LIMIT = "300/minute"
OTP_ACCOUNT_LIMIT = "100/minute"
OTP_DESTINATION_LIMIT = "20/minute"
OTP_GLOBAL_BUDGET = "1000/minute"

ROUTE_KEYS = (
    "GET /products",
    "GET /users/me",
    "GET /orders",
    "POST /orders",
    "GET /dashboard",
    "POST /otp/request",
)


@dataclass(frozen=True)
class Rule:
    rate: str
    identity: str  # ip | user | tenant | account | api_key | destination | global
    scope: str
    fail_closed: bool = False


_ENDPOINT_RULES: dict[str, tuple[tuple[str, str], ...]] = {
    "GET /products": ((IP_LIMIT, "ip"),),
    "GET /users/me": ((IP_LIMIT, "ip"), (USER_LIMIT, "user")),
    "GET /orders": ((IP_LIMIT, "ip"), (USER_LIMIT, "user")),
    "POST /orders": ((USER_LIMIT, "user"),),
    "GET /dashboard": ((USER_LIMIT, "user"),),
    "POST /otp/request": ((IP_LIMIT, "ip"), (USER_LIMIT, "user")),
}

_OTP_RULES = (
    Rule(OTP_IP_LIMIT, "ip", "otp:ip", fail_closed=True),
    Rule(OTP_ACCOUNT_LIMIT, "account", "otp:account", fail_closed=True),
    Rule(OTP_DESTINATION_LIMIT, "destination", "otp:dest", fail_closed=True),
    Rule(OTP_GLOBAL_BUDGET, "global", "otp:budget", fail_closed=True),
)


def rules_for(mode: str, route_key: str) -> list[Rule]:
    if mode == "off":
        return []
    if mode == "minimal":
        return [Rule(HIGH_LIMIT, "ip", "minimal")]
    if mode == "ip":
        return [Rule(IP_LIMIT, "ip", "ip")]
    if mode == "user":
        return [Rule(USER_LIMIT, "user", "user")]
    if mode == "dual":
        return [
            Rule(IP_LIMIT, "ip", "dual:ip"),
            Rule(USER_LIMIT, "user", "dual:user"),
        ]
    if mode == "ip_tenant":
        return [
            Rule(IP_LIMIT, "ip", "ipt:ip"),
            Rule(TENANT_LIMIT, "tenant", "ipt:tenant"),
        ]
    if mode == "user_tenant":
        return [
            Rule(USER_LIMIT, "user", "ut:user"),
            Rule(TENANT_LIMIT, "tenant", "ut:tenant"),
        ]
    if mode == "api_key":
        return [Rule(API_KEY_LIMIT, "api_key", "apikey:key")]
    if mode == "otp":
        return list(_OTP_RULES) if route_key == "POST /otp/request" else []
    if mode == "endpoint":
        return [Rule(rate, ident, f"ep:{route_key}") for rate, ident in _ENDPOINT_RULES[route_key]]
    if mode == "high":
        return [Rule(HIGH_LIMIT, ident, f"ep:{route_key}") for _, ident in _ENDPOINT_RULES[route_key]]
    raise ValueError(f"unknown mode {mode!r}")


KeyFunc = Callable[[object], str]

_IDENTITY_FUNCS: dict[str, KeyFunc] = {
    "ip": client_ip,
    "user": user_identity,
    "tenant": tenant_identity,
    "account": account_identity,
    "api_key": api_key_identity,
    "destination": destination_identity,
    "global": global_identity,
}


def key_func(identity: str) -> KeyFunc:
    try:
        return _IDENTITY_FUNCS[identity]
    except KeyError:
        raise ValueError(f"unknown identity {identity!r}") from None
