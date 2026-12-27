"""OTP request endpoint backed by a mocked provider (no real SMS)."""

from __future__ import annotations

from fastapi import Query, Request

from app.common.otp_provider import send_otp


async def request_otp(
    request: Request,
    phone: str = Query(..., min_length=3, max_length=32),
) -> dict[str, object]:
    calls = send_otp(phone)
    return {"status": "sent", "destination": phone, "provider_calls": calls}
