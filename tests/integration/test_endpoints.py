"""Baseline application correctness against real Postgres/Redis (Scenario A)."""

from __future__ import annotations

import httpx
import pytest

from tests.conftest import auth_headers, run_server

pytestmark = pytest.mark.integration


def test_baseline_endpoints_and_auth():
    with run_server("baseline", "off") as base:
        c = httpx.Client(base_url=base, timeout=20)
        # public products with filters and pagination
        r = c.get("/products", params={"page": 2, "page_size": 5, "status": "active", "min_price": "10", "max_price": "100"})
        assert r.status_code == 200
        body = r.json()
        assert body["page"] == 2 and body["page_size"] == 5 and len(body["items"]) == 5
        assert all(10 <= float(p["price"]) <= 100 and p["status"] == "active" for p in body["items"])
        assert body["total"] > 100

        r = c.get("/products", params={"q": "Smart", "page_size": 3})
        assert r.status_code == 200
        assert all("smart" in p["name"].lower() for p in r.json()["items"])

        # auth
        h = auth_headers(1)
        me = c.get("/users/me", headers=h)
        assert me.status_code == 200 and me.json()["id"] == 1 and me.json()["email"] == "user1@example.com"
        assert c.get("/users/me").status_code == 401
        assert c.get("/users/me", headers={"Authorization": "Bearer 99999.bad"}).status_code == 401
        # X-User-Id is not trusted
        spoof = c.get("/users/me", headers={"Authorization": "Bearer " + h["Authorization"].split()[1], "X-User-Id": "2"})
        assert spoof.json()["id"] == 1

        orders = c.get("/orders", headers=h, params={"page_size": 5})
        assert orders.status_code == 200
        assert all(o["user_id"] == 1 for o in orders.json()["items"])
        assert c.get("/orders").status_code == 401

        dash = c.get("/dashboard", headers=h)
        assert dash.status_code == 200
        d = dash.json()
        assert d["user_id"] == 1 and d["email"] == "user1@example.com"
        assert d["order_count"] >= len(d["recent_orders"])
        assert isinstance(d["top_products"], list)
        assert c.get("/dashboard").status_code == 401

        # create order, validate transaction and totals
        payload = {"items": [{"product_id": 1, "quantity": 2}, {"product_id": 3, "quantity": 1}]}
        before = c.get("/orders", headers=h, params={"page_size": 1}).json()["total"]
        created = c.post("/orders", headers=h, json=payload)
        assert created.status_code == 201, created.text
        o = created.json()
        assert o["user_id"] == 1 and o["status"] == "pending" and len(o["items"]) == 2
        expected = sum(float(i["unit_price"]) * i["quantity"] for i in o["items"])
        assert abs(float(o["total"]) - expected) < 0.01
        assert o["total"] == f"{expected:.2f}"
        after = c.get("/orders", headers=h, params={"page_size": 1}).json()["total"]
        assert after == before + 1
        assert c.post("/orders", headers=h, json={"items": [{"product_id": 999999, "quantity": 1}]}).status_code == 422
        assert c.post("/orders", headers=h, json={"items": [{"product_id": 1, "quantity": 0}]}).status_code == 422
        assert c.post("/orders", json=payload).status_code == 401
        # dashboard reflects the new order
        d2 = c.get("/dashboard", headers=h).json()
        assert d2["order_count"] == d["order_count"] + 1
        assert d2["recent_orders"][0]["id"] == o["id"]
