"""Deterministic database seed (idempotent on an empty schema; TRUNCATEs otherwise)."""

from __future__ import annotations

import asyncio
import os
import random
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import asyncpg

ROOT = Path(__file__).resolve().parents[1]
USERS, PRODUCTS, ORDERS = 5000, 2000, 20000
SEED = 42


def _dsn() -> str:
    return os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench"
    ).replace("+asyncpg", "")


def build_rows() -> dict[str, list[tuple]]:
    rng = random.Random(SEED)
    now = datetime.now(timezone.utc)
    base = now - timedelta(days=365)

    adjectives = ["Sleek", "Rustic", "Compact", "Pro", "Eco", "Ultra", "Classic", "Smart", "Nordic", "Alpine"]
    nouns = ["Mug", "Lamp", "Keyboard", "Backpack", "Bottle", "Notebook", "Headset", "Stand", "Charger", "Blanket", "Shelf", "Jacket"]
    users = [
        (
            i,
            f"user{i}@example.com",
            rng.choices(["active", "suspended", "pending"], weights=[96, 3, 1])[0],
            base + timedelta(seconds=i * 100),
        )
        for i in range(1, USERS + 1)
    ]
    products = []
    prices: dict[int, Decimal] = {}
    for i in range(1, PRODUCTS + 1):
        price = Decimal(rng.randrange(499, 49999)) / 100
        prices[i] = price
        products.append(
            (
                i,
                f"{rng.choice(adjectives)} {rng.choice(nouns)} {i}",
                f"Seeded product {i} for benchmark workloads.",
                price,
                rng.choices(["active", "draft", "archived"], weights=[85, 10, 5])[0],
                base + timedelta(seconds=i * 60),
            )
        )
    active_ids = [p[0] for p in products if p[4] == "active"]

    orders: list[tuple] = []
    items: list[tuple] = []
    item_id = 1
    for oid in range(1, ORDERS + 1):
        uid = rng.randrange(1, USERS + 1)
        status = rng.choices(
            ["completed", "shipped", "paid", "pending", "cancelled"], weights=[70, 10, 8, 7, 5]
        )[0]
        created = base + timedelta(seconds=rng.randrange(0, 365 * 86400))
        total = Decimal("0.00")
        for _ in range(rng.randrange(1, 5)):
            pid = rng.choice(active_ids)
            qty = rng.randrange(1, 6)
            unit = prices[pid]
            total += unit * qty
            items.append((item_id, oid, pid, qty, unit))
            item_id += 1
        orders.append((oid, uid, status, total, created))
    return {"users": users, "products": products, "orders": orders, "items": items}


async def main() -> None:
    reset = "--reset" in sys.argv or True
    conn = await asyncpg.connect(_dsn())
    try:
        schema = (ROOT / "migrations" / "001_schema.sql").read_text()
        await conn.execute(schema)
        rows = build_rows()
        if reset:
            await conn.execute(
                "TRUNCATE order_items, orders, products, users RESTART IDENTITY CASCADE"
            )
        await conn.copy_records_to_table("users", records=rows["users"], columns=["id", "email", "status", "created_at"])
        await conn.copy_records_to_table(
            "products", records=rows["products"], columns=["id", "name", "description", "price", "status", "created_at"]
        )
        await conn.copy_records_to_table(
            "orders", records=rows["orders"], columns=["id", "user_id", "status", "total", "created_at"]
        )
        await conn.copy_records_to_table(
            "order_items", records=rows["items"], columns=["id", "order_id", "product_id", "quantity", "unit_price"]
        )
        for table in ("users", "products", "orders", "order_items"):
            await conn.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT max(id) FROM {table}))"
            )
        await conn.execute("ANALYZE")
        counts = {
            t: await conn.fetchval(f"SELECT count(*) FROM {t}")
            for t in ("users", "products", "orders", "order_items")
        }
        print("seeded:", counts)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
