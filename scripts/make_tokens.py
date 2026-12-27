"""Generate signed bearer tokens: 100 users for the original mix and 1000
claimed identities (user/tenant/account/api_key) for validation workloads."""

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

from app.common.auth import (  # noqa: E402
    default_account,
    default_api_key,
    default_tenant,
    make_token,
)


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


def _entry(uid: int) -> dict[str, object]:
    return {
        "user_id": uid,
        "tenant_id": default_tenant(uid),
        "account_id": default_account(uid),
        "api_key_id": default_api_key(uid),
        "token": make_token(uid),
    }


def main() -> None:
    users = [_entry(uid) for uid in range(1, 101)]
    identities = [_entry(uid) for uid in range(1, 1001)]
    out_dir = ROOT / "k6" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "users.json").write_text(json.dumps(users, indent=1) + "\n")
    (out_dir / "identities.json").write_text(json.dumps(identities, indent=1) + "\n")
    products = asyncio.run(_active_products())
    (out_dir / "products.json").write_text(json.dumps(products) + "\n")
    print(
        f"wrote {len(users)} mix tokens, {len(identities)} identities, "
        f"{len(products)} product ids to {out_dir}"
    )


if __name__ == "__main__":
    main()
