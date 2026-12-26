"""Generate signed bearer tokens for the first 200 seeded users (for k6/tests)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import asyncpg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AUTH_SECRET", "benchmark-secret-do-not-use-in-prod")

from app.common.auth import make_token  # noqa: E402


async def _active_products() -> list[int]:
    dsn = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://bench:bench@127.0.0.1:15432/bench"
    ).replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT id FROM products WHERE status = 'active' ORDER BY id LIMIT 200"
        )
    finally:
        await conn.close()
    return [int(r["id"]) for r in rows]


def main() -> None:
    users = [{"user_id": uid, "token": make_token(uid)} for uid in range(1, 101)]
    out_dir = ROOT / "k6" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "users.json").write_text(json.dumps(users, indent=1) + "\n")
    products = asyncio.run(_active_products())
    (out_dir / "products.json").write_text(json.dumps(products) + "\n")
    print(f"wrote {len(users)} tokens and {len(products)} product ids to {out_dir}")


if __name__ == "__main__":
    main()
