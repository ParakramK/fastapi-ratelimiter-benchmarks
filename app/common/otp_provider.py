"""Mock OTP provider: counts simulated sends only (no SMS, no external cost)."""

from __future__ import annotations

_calls = 0


def send_otp(destination: str) -> int:
    global _calls
    _calls += 1
    return _calls


def stats() -> dict[str, int]:
    return {"calls": _calls}
