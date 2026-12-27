"""Unit tests for trusted auth tokens and identity helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
from types import SimpleNamespace

from app.common.auth import (
    client_ip,
    make_token,
    user_identity,
    verify_claims,
    verify_token,
)


def test_token_roundtrip_and_tamper():
    t = make_token(42)
    assert verify_token(t) == 42
    assert verify_token("42.deadbeef") is None
    assert verify_token("not-a-token") is None
    assert verify_token(t.replace("42.", "43.", 1)) is None


def test_signed_claims_roundtrip_and_tamper():
    t = make_token(7, tenant_id=3, account_id=9, api_key_id=4)
    assert verify_claims(t) == {
        "user_id": 7,
        "tenant_id": 3,
        "account_id": 9,
        "api_key_id": 4,
    }
    assert verify_token(t) == 7
    # changing a claim invalidates the signature
    assert verify_claims(t.replace("3.", "4.", 1)) is None
    # legacy two-part token (uid.hmac(user:uid)) still resolves with defaults
    secret = "benchmark-secret-do-not-use-in-prod"
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), b"user:42", hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    assert verify_claims(f"42.{sig}") == {
        "user_id": 42,
        "tenant_id": 1,
        "account_id": 42,
        "api_key_id": 5,
    }
    assert verify_claims(f"42.{sig[:-1]}x") is None


def test_user_identity_anonymous_is_per_ip_not_shared_empty_string():
    req_a = SimpleNamespace(state=SimpleNamespace(), client=SimpleNamespace(host="10.0.0.1"))
    req_b = SimpleNamespace(state=SimpleNamespace(), client=SimpleNamespace(host="10.0.0.2"))
    req_auth = SimpleNamespace(state=SimpleNamespace(user_id=7), client=SimpleNamespace(host="10.0.0.1"))
    assert user_identity(req_a) == "anon:10.0.0.1"
    assert user_identity(req_b) == "anon:10.0.0.2"
    assert user_identity(req_auth) == "u:7"
    assert client_ip(req_a) == "10.0.0.1"
    assert user_identity(req_a) != user_identity(req_b)
    assert user_identity(req_a) not in ("", "anon")
