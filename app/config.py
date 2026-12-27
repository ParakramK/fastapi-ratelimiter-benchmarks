"""Environment-driven settings shared by every candidate."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

CANDIDATES = ("baseline", "redis_sdk", "slowapi", "limits_direct")
MODES = (
    "off",
    "minimal",
    "ip",
    "user",
    "dual",
    "ip_tenant",
    "user_tenant",
    "api_key",
    "otp",
    "endpoint",
    "high",
)


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    candidate: str
    rate_mode: str
    redis_max_connections: int
    redis_socket_timeout: float
    redis_socket_connect_timeout: float
    db_pool_size: int
    db_max_overflow: int
    db_pool_timeout: float
    auth_secret: str
    fail_mode: str
    metrics_dir: str | None
    slowapi_swallow_errors: bool

    @property
    def fail_closed(self) -> bool:
        return self.fail_mode == "closed"


@lru_cache
def get_settings() -> Settings:
    candidate = os.getenv("CANDIDATE", "baseline")
    mode = os.getenv("RATE_MODE", "off")
    if candidate not in CANDIDATES:
        raise ValueError(f"CANDIDATE must be one of {CANDIDATES}, got {candidate!r}")
    if mode not in MODES:
        raise ValueError(f"RATE_MODE must be one of {MODES}, got {mode!r}")
    fail_mode = os.getenv("RATE_FAIL_MODE", "open").lower()
    if fail_mode not in ("open", "closed"):
        raise ValueError(f"RATE_FAIL_MODE must be open or closed, got {fail_mode!r}")
    return Settings(
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench",
        ),
        redis_url=os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"),
        candidate=candidate,
        rate_mode=mode,
        redis_max_connections=int(os.getenv("REDIS_MAX_CONNECTIONS", "300")),
        redis_socket_timeout=float(os.getenv("REDIS_SOCKET_TIMEOUT", "2.0")),
        redis_socket_connect_timeout=float(
            os.getenv("REDIS_SOCKET_CONNECT_TIMEOUT", "2.0")
        ),
        db_pool_size=int(os.getenv("DB_POOL_SIZE", "10")),
        db_max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "10")),
        db_pool_timeout=float(os.getenv("DB_POOL_TIMEOUT", "30")),
        auth_secret=os.getenv("AUTH_SECRET", "benchmark-secret-do-not-use-in-prod"),
        fail_mode=fail_mode,
        metrics_dir=os.getenv("METRICS_DIR") or None,
        slowapi_swallow_errors=os.getenv("SLOWAPI_SWALLOW_ERRORS", "0") == "1",
    )
