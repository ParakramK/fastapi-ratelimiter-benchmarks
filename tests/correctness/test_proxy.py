"""Trusted proxy handling: X-Forwarded-For is honored only from trusted peers."""

from __future__ import annotations

import asyncio

import pytest

from tests.conftest import CANDIDATES, aburst, assert_statuses, product

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("cand", CANDIDATES)
def test_trusted_proxy_uses_forwarded_client_ip(cand):
    from tests.conftest import run_server

    with run_server(cand, "ip") as base:
        # two forwarded IPs from the trusted loopback proxy get separate buckets
        assert asyncio.run(aburst(base, [product("10.7.0.1")] * 300)) == [200] * 300
        assert asyncio.run(aburst(base, [product("10.7.0.2")])) == [200]
        assert asyncio.run(aburst(base, [product("10.7.0.1")])) == [429]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_untrusted_peer_cannot_spoof_forwarded_ip(cand):
    from tests.conftest import run_server

    # loopback is not in the trusted proxy list, so X-Forwarded-For is ignored
    with run_server(cand, "ip", forwarded_allow_ips="10.0.0.1") as base:
        codes = asyncio.run(aburst(base, [product(f"10.7.1.{i % 250}") for i in range(305)]))
        assert_statuses(codes, 300, 5)


@pytest.mark.parametrize("cand", CANDIDATES)
def test_trusted_proxy_uses_rightmost_forwarded_entry(cand):
    from tests.conftest import run_server

    # proxy appends the real peer on the right; earlier entries are client-supplied
    with run_server(cand, "ip") as base:
        specs = [product("1.2.3.4, 10.7.2.1") for _ in range(300)]
        assert asyncio.run(aburst(base, specs)) == [200] * 300
        # rotating the spoofed left entry must not open a new bucket
        assert asyncio.run(aburst(base, [product(f"9.9.9.{i}, 10.7.2.1") for i in range(5)])) == [429] * 5
        assert asyncio.run(aburst(base, [product("10.7.2.2")])) == [200]


@pytest.mark.parametrize("cand", CANDIDATES)
def test_anonymous_clients_group_by_peer_without_header(cand):
    from tests.conftest import run_server

    with run_server(cand, "ip") as base:
        # no XFF: identity falls back to the socket peer (127.0.0.1)
        specs = [("GET", "/products?page_size=1", {}, None)] * 300
        assert asyncio.run(aburst(base, specs)) == [200] * 300
        assert asyncio.run(aburst(base, specs[:1])) == [429]
