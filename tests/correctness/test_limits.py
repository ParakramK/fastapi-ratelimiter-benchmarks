"""Quota correctness for Scenarios C, D, E and F against real Postgres/Redis."""

from __future__ import annotations

import asyncio

import pytest

from tests.conftest import (
    CANDIDATES,
    aburst,
    assert_statuses,
    auth_headers,
    product,
    redis_client,
    run_server,
)

pytestmark = pytest.mark.integration

PRODUCT = ("GET", "/products?page_size=1", {}, None)
ORDERS = ("GET", "/orders?page_size=1", {}, None)
ME = ("GET", "/users/me", {}, None)
DASH = ("GET", "/dashboard", {}, None)
ORDER_BODY = {"items": [{"product_id": 1, "quantity": 1}]}
POST_ORDER = ("POST", "/orders", {}, ORDER_BODY)


@pytest.mark.parametrize("cand", CANDIDATES)
def test_per_ip_shared_and_independent(cand):
    with run_server(cand, "ip") as base:
        codes = asyncio.run(aburst(base, [product("10.1.0.1")] * 310))
        assert_statuses(codes, 300, 10)
        # another IP has its own quota
        codes = asyncio.run(aburst(base, [product("10.1.0.2")] * 5))
        assert_statuses(codes, 5, 0)
        # fill the second IP's quota, then a different endpoint still shares it
        codes = asyncio.run(aburst(base, [product("10.1.0.2")] * 295))
        assert_statuses(codes, 295, 0)
        codes = asyncio.run(
            aburst(base, [("GET", "/dashboard", {"X-Forwarded-For": "10.1.0.2", **auth_headers(1)}, None)])
        )
        assert codes == [429]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_per_ip_quota_is_global_across_endpoints(cand):
    ip = "10.1.0.3"
    with run_server(cand, "ip") as base:
        specs = []
        for _ in range(60):
            specs.append(("GET", "/products?page_size=1", {"X-Forwarded-For": ip, **auth_headers(20)}, None))
            specs.append(("GET", "/users/me", {"X-Forwarded-For": ip, **auth_headers(20)}, None))
            specs.append(("GET", "/orders?page_size=1", {"X-Forwarded-For": ip, **auth_headers(20)}, None))
            specs.append(("POST", "/orders", {"X-Forwarded-For": ip, **auth_headers(20)}, ORDER_BODY))
            specs.append(("GET", "/dashboard", {"X-Forwarded-For": ip, **auth_headers(20)}, None))
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 300, 0)
        # a different user from the same IP is still bound by the shared IP quota
        codes = asyncio.run(aburst(base, [product(ip, user=21)]))
        assert codes == [429]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_per_user_shared_and_independent(cand):
    with run_server(cand, "user") as base:
        codes = asyncio.run(aburst(base, [product("10.2.0.1", user=1)] * 110))
        assert_statuses(codes, 100, 10)
        # another user is independent even from the same IP
        assert asyncio.run(aburst(base, [product("10.2.0.1", user=2)] * 5)) == [200] * 5


@pytest.mark.parametrize("cand", CANDIDATES)
def test_per_user_quota_shared_across_endpoints(cand):
    with run_server(cand, "user") as base:
        h = {"X-Forwarded-For": "10.2.0.2", **auth_headers(30)}
        specs = []
        for _ in range(20):
            specs.append(("GET", "/products?page_size=1", h, None))
            specs.append(("GET", "/users/me", h, None))
            specs.append(("GET", "/orders?page_size=1", h, None))
            specs.append(("POST", "/orders", h, ORDER_BODY))
            specs.append(("GET", "/dashboard", h, None))
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 100, 0)
        assert asyncio.run(aburst(base, [("GET", "/products?page_size=1", h, None)])) == [429]
        # a different user is unaffected
        assert asyncio.run(aburst(base, [("GET", "/products?page_size=1", {"X-Forwarded-For": "10.2.0.2", **auth_headers(31)}, None)])) == [200]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_anonymous_identity_policy_is_per_ip_bucket(cand):
    with run_server(cand, "user") as base:
        codes = asyncio.run(aburst(base, [product("10.2.0.3")] * 105))
        assert_statuses(codes, 100, 5)
        # another anonymous IP is not pooled into the same bucket
        assert asyncio.run(aburst(base, [product("10.2.0.4")] * 3)) == [200] * 3
        # an authenticated user on the first IP has its own counter
        assert asyncio.run(aburst(base, [product("10.2.0.3", user=32)] * 3)) == [200] * 3


@pytest.mark.parametrize("cand", CANDIDATES)
def test_user_identity_not_taken_from_header(cand):
    with run_server(cand, "user") as base:
        # user 1's token plus a spoofed X-User-Id: 2 must spend user 1's quota
        specs = [product("10.2.0.5", user=1) for _ in range(100)]
        for s in specs:
            s[2]["X-User-Id"] = "2"
        assert asyncio.run(aburst(base, specs)) == [200] * 100
        assert asyncio.run(aburst(base, [product("10.2.0.5", user=1)])) == [429]
        assert asyncio.run(aburst(base, [product("10.2.0.5", user=2)])) == [200]


# ---------------------------------------------------------------- dual limits


def _dual_keys(ip: str, user: int) -> list[bytes]:
    r = redis_client()
    try:
        return [k for k in r.keys("*") if ip.encode() in k or f"u:{user}".encode() in k or f"/{user}/".encode() in k]
    finally:
        r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_dual_same_user_same_ip(cand):
    ip, user = "10.3.0.1", 40
    with run_server(cand, "dual") as base:
        codes = asyncio.run(aburst(base, [product(ip, user=user)] * 150))
        assert_statuses(codes, 100, 50)
        r = redis_client()
        try:
            keys = [k.decode() for k in r.keys("*")]
            ip_keys = [k for k in keys if ip in k]
            user_keys = [k for k in keys if f"u:{user}" in k or f"/{user}/" in k]
            assert ip_keys and user_keys and set(ip_keys) != set(user_keys), keys
            # both independent counters were touched; the IP quota (300) did not reject
            assert len(ip_keys) == 1 and len(user_keys) == 1
            assert int(r.get(ip_keys[0])) == 150
            assert int(r.get(user_keys[0])) in (100, 150)
        finally:
            r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_dual_different_users_same_ip_and_same_user_different_ips(cand):
    with run_server(cand, "dual") as base:
        # different users, same IP: independent user quotas
        same_ip = [product("10.3.0.2", user=u) for u in (41, 42) for _ in range(60)]
        assert asyncio.run(aburst(base, same_ip)) == [200] * 120
        # same user, different IPs: shared user quota, independent IP counters
        rotating = [product("10.3.1.1", user=43)] * 60 + [product("10.3.1.2", user=43)] * 60
        codes = asyncio.run(aburst(base, rotating))
        assert_statuses(codes, 100, 20)
        r = redis_client()
        try:
            keys = [k.decode() for k in r.keys("*")]
            assert sum("10.3.1.1" in k for k in keys) == 1
            assert sum("10.3.1.2" in k for k in keys) == 1
        finally:
            r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_dual_many_concurrent_users_sharing_ip_compete_for_both_quotas(cand):
    ip = "10.3.0.3"
    with run_server(cand, "dual") as base:
        # 5 users x 20: well inside both quotas
        codes = asyncio.run(aburst(base, [product(ip, user=u) for u in range(50, 55) for _ in range(20)]))
        assert codes == [200] * 100
        # 4 users x 80 = 320 from one IP: user quotas allow all, IP quota allows 300
        ip2 = "10.3.0.4"
        specs = [product(ip2, user=u) for u in range(60, 64) for _ in range(80)]
        codes = asyncio.run(aburst(base, specs))
        assert_statuses(codes, 300, 20)
        # every user stayed under its own 100/min quota
        r = redis_client()
        try:
            keys = [k.decode() for k in r.keys("*")]
            for u in range(60, 64):
                ukeys = [k for k in keys if f"u:{u}" in k or f"/{u}/" in k]
                assert len(ukeys) == 1
                assert int(r.get(ukeys[0])) <= 100
        finally:
            r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_dual_different_users_different_ips_are_independent(cand):
    with run_server(cand, "dual") as base:
        specs = [product(f"10.3.2.{i}", user=70 + i) for i in range(5) for _ in range(30)]
        assert asyncio.run(aburst(base, specs)) == [200] * 150


@pytest.mark.parametrize("cand", CANDIDATES)
def test_dual_anonymous_uses_per_ip_anonymous_bucket(cand):
    with run_server(cand, "dual") as base:
        codes = asyncio.run(aburst(base, [product("10.3.3.1")] * 105))
        assert_statuses(codes, 100, 5)
        assert asyncio.run(aburst(base, [product("10.3.3.2")] * 3)) == [200] * 3
        assert asyncio.run(aburst(base, [product("10.3.3.1", user=80)] * 3)) == [200] * 3


# -------------------------------------------------------- endpoint-specific


@pytest.mark.parametrize("cand", CANDIDATES)
def test_endpoint_policies_do_not_leak_between_routes(cand):
    with run_server(cand, "endpoint") as base:
        ip = "10.4.0.1"
        h = {"X-Forwarded-For": ip, **auth_headers(90)}
        # POST /orders: user-only, 100/min
        codes = asyncio.run(aburst(base, [("POST", "/orders", h, ORDER_BODY)] * 100))
        assert sorted(set(codes)) == [201]
        assert asyncio.run(aburst(base, [("POST", "/orders", h, ORDER_BODY)])) == [429]
        # independent counters for the other endpoints of the same user
        assert asyncio.run(aburst(base, [("GET", "/dashboard", h, None)])) == [200]
        assert asyncio.run(aburst(base, [("GET", "/orders?page_size=1", h, None)])) == [200]
        assert asyncio.run(aburst(base, [("GET", "/users/me", h, None)])) == [200]
        assert asyncio.run(aburst(base, [product(ip, user=90)])) == [200]
        # GET /dashboard: user-only, 100/min
        codes = asyncio.run(aburst(base, [("GET", "/dashboard", h, None)] * 99))
        assert codes == [200] * 99
        assert asyncio.run(aburst(base, [("GET", "/dashboard", h, None)])) == [429]
        assert asyncio.run(aburst(base, [("GET", "/users/me", h, None)])) == [200]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_endpoint_products_ip_only_and_user_plus_ip_routes(cand):
    ip = "10.4.0.2"
    with run_server(cand, "endpoint") as base:
        # GET /products is IP-only: 300/min
        codes = asyncio.run(aburst(base, [product(ip)] * 305))
        assert_statuses(codes, 300, 5)
        # separate IP counter for GET /users/me even without auth -> 401 is still past the limiter
        r = asyncio.run(aburst(base, [("GET", "/users/me", {"X-Forwarded-For": ip}, None)]))
        assert r == [401]

        # GET /users/me (user+IP): three users x 100 = 300, then the IP quota binds
        ip2 = "10.4.0.3"
        for u in (91, 92, 93):
            specs = [("GET", "/users/me", {"X-Forwarded-For": ip2, **auth_headers(u)}, None)] * 100
            assert asyncio.run(aburst(base, specs)) == [200] * 100
        codes = asyncio.run(aburst(base, [("GET", "/users/me", {"X-Forwarded-For": ip2, **auth_headers(94)}, None)]))
        assert codes == [429]
        # the same user on another IP still passes the IP quota and has its own user counter
        codes = asyncio.run(aburst(base, [("GET", "/users/me", {"X-Forwarded-For": "10.4.0.4", **auth_headers(94)}, None)]))
        assert codes == [200]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_endpoint_post_orders_user_only_not_per_ip(cand):
    ip = "10.4.0.5"
    with run_server(cand, "endpoint") as base:
        h = {"X-Forwarded-For": ip, **auth_headers(95)}
        codes = asyncio.run(aburst(base, [("POST", "/orders", h, ORDER_BODY)] * 100))
        assert sorted(set(codes)) == [201]
        # 101st from a different IP still rejected (user-only policy)
        h2 = {"X-Forwarded-For": "10.4.0.6", **auth_headers(95)}
        assert asyncio.run(aburst(base, [("POST", "/orders", h2, ORDER_BODY)])) == [429]
        # another user from the same IP passes (IP is not part of this policy)
        h3 = {"X-Forwarded-For": ip, **auth_headers(96)}
        assert asyncio.run(aburst(base, [("POST", "/orders", h3, ORDER_BODY)])) == [201]


# ------------------------------------------------- counter accounting / atomicity


def _keys_containing(parts: tuple[str, ...]) -> list[str]:
    r = redis_client()
    try:
        keys = [k.decode() for k in r.keys("*")]
        return [k for k in keys if any(p in k for p in parts)]
    finally:
        r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_over_limit_attempts_are_counted_differently_by_backend(cand):
    """Observed with 310 requests against a 300/min IP quota.

    SDK INCREX UBOUND leaves the counter unchanged on rejection (stays at 300).
    limits-based paths INCR first and compare after, so all 310 are counted.
    """
    ip = "10.3.4.1"
    with run_server(cand, "ip") as base:
        codes = asyncio.run(aburst(base, [product(ip)] * 310))
        assert_statuses(codes, 300, 10)
        keys = _keys_containing((ip,))
        assert len(keys) == 1, keys
        r = redis_client()
        try:
            value = int(r.get(keys[0]))
            assert value == (300 if cand == "redis_sdk" else 310), (cand, value)
            assert 0 < r.ttl(keys[0]) <= 60
        finally:
            r.close()


@pytest.mark.parametrize("cand", CANDIDATES)
def test_dual_rule_order_and_counter_accounting(cand):
    """150 requests (same IP and user) against 300/min IP + 100/min user.

    All candidates evaluate the IP rule first, so its counter sees all 150.
    On the user rule, the SDK counts only allowed hits (100); limits-based paths
    count all attempts (150). Either way one request is rejected by the user
    rule after spending an IP slot: the two checks are not one atomic unit.
    """
    ip, user = "10.3.4.2", 81
    with run_server(cand, "dual") as base:
        codes = asyncio.run(aburst(base, [product(ip, user=user)] * 150))
        assert_statuses(codes, 100, 50)
        ip_keys = _keys_containing((ip,))
        user_keys = [
            k for k in _keys_containing((f"u:{user}", f"/{user}/"))
            if k not in ip_keys
        ]
        assert len(ip_keys) == 1 and len(user_keys) == 1, (ip_keys, user_keys)
        r = redis_client()
        try:
            ip_value = int(r.get(ip_keys[0]))
            user_value = int(r.get(user_keys[0]))
            assert ip_value == 150, (cand, ip_value)
            assert user_value == (100 if cand == "redis_sdk" else 150), (cand, user_value)
        finally:
            r.close()
