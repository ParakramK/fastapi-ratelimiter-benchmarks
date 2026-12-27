"""Trusted authentication state and rate-limit identity keys.

Identity comes from a signed bearer token (HMAC-SHA256 over user, tenant,
account and API-key claims), never from a client-supplied identity header. The
client IP comes from the ASGI scope, which Uvicorn's ProxyHeadersMiddleware
rewrites only for trusted peers.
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


def default_tenant(user_id: int) -> int:
    return (user_id - 1) // 50 + 1


def default_account(user_id: int) -> int:
    return user_id


def default_api_key(user_id: int) -> int:
    return ((user_id - 1) // 10) % 5 + 1


def _sign(claims: tuple[int, int, int, int]) -> str:
    user_id, tenant_id, account_id, api_key_id = claims
    payload = (
        f"user:{user_id}|tenant:{tenant_id}|account:{account_id}|key:{api_key_id}"
    ).encode()
    return _b64(hmac.new(get_settings().auth_secret.encode(), payload, hashlib.sha256).digest())


def make_token(
    user_id: int,
    tenant_id: int | None = None,
    account_id: int | None = None,
    api_key_id: int | None = None,
) -> str:
    claims = (
        user_id,
        default_tenant(user_id) if tenant_id is None else tenant_id,
        default_account(user_id) if account_id is None else account_id,
        default_api_key(user_id) if api_key_id is None else api_key_id,
    )
    return ".".join(str(c) for c in claims) + "." + _sign(claims)


def verify_claims(token: str) -> dict[str, int] | None:
    parts = token.split(".")
    if len(parts) == 2:
        # legacy two-part tokens are still accepted: uid.signature
        try:
            user_id = int(parts[0])
        except ValueError:
            return None
        legacy = _b64(
            hmac.new(
                get_settings().auth_secret.encode(),
                f"user:{user_id}".encode(),
                hashlib.sha256,
            ).digest()
        )
        if not hmac.compare_digest(parts[1], legacy):
            return None
        return {
            "user_id": user_id,
            "tenant_id": default_tenant(user_id),
            "account_id": default_account(user_id),
            "api_key_id": default_api_key(user_id),
        }
    if len(parts) != 5:
        return None
    try:
        claims = tuple(int(p) for p in parts[:4])
    except ValueError:
        return None
    expected = make_token(*claims).split(".")[4]
    if not hmac.compare_digest(parts[4], expected):
        return None
    user_id, tenant_id, account_id, api_key_id = claims
    return {
        "user_id": user_id,
        "tenant_id": tenant_id,
        "account_id": account_id,
        "api_key_id": api_key_id,
    }


def verify_token(token: str) -> int | None:
    claims = verify_claims(token)
    return claims["user_id"] if claims else None


def client_ip(request: Request) -> str:
    """IP from scope["client"] (post proxy-header processing)."""
    return request.client.host if request.client else "unknown"


def user_identity(request: Request) -> str:
    """Authenticated user, or a per-IP anonymous bucket (never one shared key)."""
    uid = getattr(request.state, "user_id", None)
    return f"u:{uid}" if uid is not None else f"anon:{client_ip(request)}"


def tenant_identity(request: Request) -> str:
    tid = getattr(request.state, "tenant_id", None)
    return f"t:{tid}" if tid is not None else f"anon:{client_ip(request)}"


def account_identity(request: Request) -> str:
    aid = getattr(request.state, "account_id", None)
    return f"acct:{aid}" if aid is not None else f"anon:{client_ip(request)}"


def api_key_identity(request: Request) -> str:
    kid = getattr(request.state, "api_key_id", None)
    return f"key:{kid}" if kid is not None else f"anon:{client_ip(request)}"


def destination_identity(request: Request) -> str:
    params = getattr(request, "query_params", {})
    phone = params.get("phone") if params is not None else None
    return f"dest:{phone}" if phone else "dest:unknown"


def global_identity(request: Request) -> str:
    return "global"


async def get_optional_user(request: Request) -> int | None:
    """Resolve trusted identity once per request; public routes stay public."""
    header = request.headers.get("authorization")
    claims: dict[str, int] | None = None
    if header:
        match = _BEARER.match(header)
        if not match:
            raise _unauthorized("Invalid Authorization header")
        claims = verify_claims(match.group(1))
        if claims is None:
            raise _unauthorized("Invalid or expired token")
    request.state.user_id = claims["user_id"] if claims else None
    request.state.tenant_id = claims["tenant_id"] if claims else None
    request.state.account_id = claims["account_id"] if claims else None
    request.state.api_key_id = claims["api_key_id"] if claims else None
    return request.state.user_id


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
