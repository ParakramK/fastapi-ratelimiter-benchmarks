"""Trusted authentication state and rate-limit identity keys.

Identity comes from a signed bearer token (HMAC-SHA256 over the user id), never
from a client-supplied user header. The client IP comes from the ASGI scope,
which Uvicorn's ProxyHeadersMiddleware rewrites only for trusted peers.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re

from fastapi import Depends, HTTPException, Request

from app.config import get_settings

_BEARER = re.compile(r"^Bearer\s+(\S+)$")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def make_token(user_id: int) -> str:
    settings = get_settings()
    sig = hmac.new(
        settings.auth_secret.encode(), f"user:{user_id}".encode(), hashlib.sha256
    ).digest()
    return f"{user_id}.{_b64(sig)}"


def verify_token(token: str) -> int | None:
    try:
        uid_text, sig = token.split(".", 1)
        uid = int(uid_text)
    except ValueError:
        return None
    expected = make_token(uid).split(".", 1)[1]
    return uid if hmac.compare_digest(sig, expected) else None


def client_ip(request: Request) -> str:
    """IP from scope["client"] (post proxy-header processing)."""
    return request.client.host if request.client else "unknown"


def user_identity(request: Request) -> str:
    """Authenticated user, or a per-IP anonymous bucket (never one shared key)."""
    uid = getattr(request.state, "user_id", None)
    return f"u:{uid}" if uid is not None else f"anon:{client_ip(request)}"


async def get_optional_user(request: Request) -> int | None:
    """Resolve trusted identity once per request; public routes stay public."""
    header = request.headers.get("authorization")
    uid: int | None = None
    if header:
        match = _BEARER.match(header)
        if not match:
            raise _unauthorized("Invalid Authorization header")
        uid = verify_token(match.group(1))
        if uid is None:
            raise _unauthorized("Invalid or expired token")
    request.state.user_id = uid
    return uid


async def get_current_user(
    user_id: int | None = Depends(get_optional_user),
) -> int:
    if user_id is None:
        raise _unauthorized("Not authenticated")
    return user_id


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )
