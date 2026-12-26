"""Unit tests for trusted auth tokens and identity helpers."""

from __future__ import annotations

from types import SimpleNamespace

from app.common.auth import client_ip, make_token, user_identity, verify_token


def test_token_roundtrip_and_tamper():
    t = make_token(42)
    assert verify_token(t) == 42
    assert verify_token("42.deadbeef") is None
    assert verify_token("not-a-token") is None
    assert verify_token(t.replace("42.", "43.", 1)) is None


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
