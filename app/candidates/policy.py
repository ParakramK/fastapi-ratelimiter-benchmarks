"""Per-endpoint rules shared by all candidates (same limits, identities, scopes)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

IP_LIMIT = "300/minute"
USER_LIMIT = "100/minute"
HIGH_LIMIT = "1000000/minute"

ROUTE_KEYS = (
    "GET /products",
    "GET /users/me",
    "GET /orders",
    "POST /orders",
    "GET /dashboard",
)


@dataclass(frozen=True)
class Rule:
    rate: str
    identity: str  # "ip" | "user"
    scope: str


_ENDPOINT_RULES: dict[str, tuple[tuple[str, str], ...]] = {
    "GET /products": ((IP_LIMIT, "ip"),),
    "GET /users/me": ((IP_LIMIT, "ip"), (USER_LIMIT, "user")),
    "GET /orders": ((IP_LIMIT, "ip"), (USER_LIMIT, "user")),
    "POST /orders": ((USER_LIMIT, "user"),),
    "GET /dashboard": ((USER_LIMIT, "user"),),
}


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
    if mode == "endpoint":
        return [Rule(rate, ident, f"ep:{route_key}") for rate, ident in _ENDPOINT_RULES[route_key]]
    if mode == "high":
        return [Rule(HIGH_LIMIT, ident, f"ep:{route_key}") for _, ident in _ENDPOINT_RULES[route_key]]
    raise ValueError(f"unknown mode {mode!r}")


KeyFunc = Callable[[object], str]
