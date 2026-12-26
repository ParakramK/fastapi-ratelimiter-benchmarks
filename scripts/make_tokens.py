"""Generate signed bearer tokens for the first 200 seeded users (for k6/tests)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AUTH_SECRET", "benchmark-secret-do-not-use-in-prod")

from app.common.auth import make_token  # noqa: E402


def main() -> None:
    users = [{"user_id": uid, "token": make_token(uid)} for uid in range(1, 201)]
    out = ROOT / "k6" / "data" / "users.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(users, indent=1) + "\n")
    print(f"wrote {len(users)} tokens to {out}")


if __name__ == "__main__":
    main()
