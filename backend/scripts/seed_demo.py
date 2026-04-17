#!/usr/bin/env python3
"""
Seed realistic required_balance values on sub-accounts for a demo deal.

Usage:
  uv run python scripts/seed_demo.py <deal_id>

Requires: MongoDB reachable per .env (MONGODB_URI, MONGODB_DATABASE).
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow `uv run python scripts/seed_demo.py` from repo root or backend/
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pymongo import MongoClient  # noqa: E402

from config import get_settings  # noqa: E402

# Amounts in INR (matches demo narrative in context.md)
AMOUNTS_BY_TYPE: dict[str, float] = {
    "TAXES": 500_000.0,
    "AUTHORITY_PAYMENT": 800_000.0,
    "SENIOR_DEBT_SERVICE": 3_000_000.0,
    "MAJOR_MAINTENANCE_RESERVE": 500_000.0,
    "DEBT_SERVICE_RESERVE": 200_000.0,
    "OM_EXPENSE": 1_000_000.0,
    "DISTRIBUTION": 0.0,
}


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: uv run python scripts/seed_demo.py <deal_id>", file=sys.stderr)
        sys.exit(1)
    deal_id = sys.argv[1].strip()
    s = get_settings()
    client = MongoClient(s.mongodb_uri)
    db = client[s.mongodb_database]
    coll = db.sub_accounts

    cursor = list(coll.find({"deal_id": deal_id}))
    if not cursor:
        print(f"No sub_accounts found for deal_id={deal_id!r}.", file=sys.stderr)
        sys.exit(1)

    updated = 0
    for doc in cursor:
        at = doc.get("account_type")
        if doc.get("is_master"):
            bal = 0.0
        elif at == "DISTRIBUTION":
            bal = 0.0
        elif at in AMOUNTS_BY_TYPE:
            bal = float(AMOUNTS_BY_TYPE[at])
        else:
            continue
        res = coll.update_one({"_id": doc["_id"]}, {"$set": {"required_balance": bal}})
        if res.modified_count:
            updated += 1

    print(f"Updated required_balance on {updated} sub_account document(s) for deal_id={deal_id!r}.")
    print()
    print("Deposit ₹1,00,00,000 to master account to fully fund all sub-accounts")


if __name__ == "__main__":
    main()
