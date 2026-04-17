#!/usr/bin/env python3
"""
Insert or remove mock deals with consistent relationships across
`deals`, `sub_accounts`, and `transactions`.

Every inserted document includes mock_flag: "Y" so you can delete with:

  db.transactions.deleteMany({ mock_flag: "Y" })
  db.sub_accounts.deleteMany({ mock_flag: "Y" })
  db.deals.deleteMany({ mock_flag: "Y" })

Run from backend/ (or repo root with path adjusted):

  uv run python scripts/mock_deal_data.py seed
  uv run python scripts/mock_deal_data.py cleanup

`seed` also adds each mock deal_id to concessionaire / lenders_rep / authority
users' deal_ids (same pattern as production party access). `cleanup` removes
those ids from users.

Requires: MongoDB per .env (MONGODB_URI, MONGODB_DATABASE). An escrow_bank user
must exist (uses first escrow_bank by email for created_by / executed_by).
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pymongo import MongoClient  # noqa: E402

from config import get_settings  # noqa: E402

MOCK_FLAG = "Y"
MOCK_TAG = "mock_deal_data_script"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _escrow_actor(db) -> dict[str, Any]:
    u = db.users.find_one({"role": "escrow_bank"}, sort=[("email", 1)])
    if not u:
        u = db.users.find_one({"email": "escrow@escrowos.local"})
    if not u:
        print("No escrow_bank user found. Seed demo users (API startup) first.", file=sys.stderr)
        sys.exit(1)
    return u


def _deal_doc(
    deal_id: str,
    deal_name: str,
    description: str,
    escrow_user_id: str,
    now: datetime,
    waterfall_rules: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "deal_id": deal_id,
        "deal_name": deal_name,
        "description": description,
        "status": "ACTIVE",
        "contract_pdf_url": "",
        "ingested_at": now,
        "activated_at": now,
        "parties": {},
        "key_dates": {},
        "project": {"currency": "INR"},
        "waterfall_rules": waterfall_rules,
        "cure_periods": {},
        "notification_rules": {},
        "extraction_draft": None,
        "extraction_review_status": "APPROVED",
        "extraction_confidence": None,
        "created_at": now,
        "created_by": escrow_user_id,
        "mock_flag": MOCK_FLAG,
        "mock_tag": MOCK_TAG,
    }


def _sub(
    account_id: str,
    deal_id: str,
    account_type: str,
    account_name: str,
    *,
    is_master: bool,
    waterfall_priority: int | None,
    current_balance: float,
    required_balance: float | None,
    now: datetime,
) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "deal_id": deal_id,
        "account_type": account_type,
        "account_name": account_name,
        "waterfall_priority": waterfall_priority,
        "currency": "INR",
        "current_balance": float(current_balance),
        "required_balance": required_balance,
        "last_updated": now,
        "bank_account_number": None,
        "is_master": is_master,
        "mock_flag": MOCK_FLAG,
        "mock_tag": MOCK_TAG,
    }


def seed_bundle_alpha(db, escrow: dict[str, Any]) -> str:
    """
    Deal A: master receives 10M INFLOW, then 1M to TAXES + 2M to OM_EXPENSE (WATERFALL + RUN).
    Final balances: master 7M, TAXES 1M, OM 2M, DISTRIBUTION 0.
    """
    now = _now()
    uid = escrow["user_id"]
    deal_id = str(uuid.uuid4())
    master_id = str(uuid.uuid4())
    taxes_id = str(uuid.uuid4())
    om_id = str(uuid.uuid4())
    dist_id = str(uuid.uuid4())

    rules = [
        {"priority": 1, "account_type": "TAXES", "description": "Mock — taxes priority"},
        {"priority": 2, "account_type": "OM_EXPENSE", "description": "Mock — O&M priority"},
        {"priority": 99, "account_type": "DISTRIBUTION", "description": "Mock — surplus"},
    ]

    db.deals.insert_one(
        _deal_doc(
            deal_id,
            "MOCK — Highway escrow (alpha)",
            "Script-seeded deal for demos. Safe to delete via mock_flag.",
            uid,
            now,
            rules,
        )
    )

    db.sub_accounts.insert_many(
        [
            _sub(
                master_id,
                deal_id,
                "MASTER",
                "Master Escrow Account",
                is_master=True,
                waterfall_priority=None,
                current_balance=7_000_000.0,
                required_balance=None,
                now=now,
            ),
            _sub(
                taxes_id,
                deal_id,
                "TAXES",
                "Mock — Taxes bucket",
                is_master=False,
                waterfall_priority=1,
                current_balance=1_000_000.0,
                required_balance=1_000_000.0,
                now=now,
            ),
            _sub(
                om_id,
                deal_id,
                "OM_EXPENSE",
                "Mock — O&M bucket",
                is_master=False,
                waterfall_priority=2,
                current_balance=2_000_000.0,
                required_balance=2_000_000.0,
                now=now,
            ),
            _sub(
                dist_id,
                deal_id,
                "DISTRIBUTION",
                "Mock — Distribution",
                is_master=False,
                waterfall_priority=99,
                current_balance=0.0,
                required_balance=0.0,
                now=now,
            ),
        ]
    )

    run_id = str(uuid.uuid4())
    t0 = now
    t1 = datetime.fromtimestamp(now.timestamp() + 1, tz=timezone.utc)
    t2 = datetime.fromtimestamp(now.timestamp() + 2, tz=timezone.utc)
    t3 = datetime.fromtimestamp(now.timestamp() + 3, tz=timezone.utc)

    tx_in = str(uuid.uuid4())
    tx_w1 = str(uuid.uuid4())
    tx_w2 = str(uuid.uuid4())
    tx_run = str(uuid.uuid4())

    db.transactions.insert_many(
        [
            {
                "transaction_id": tx_in,
                "deal_id": deal_id,
                "transaction_type": "INFLOW",
                "from_account_id": None,
                "to_account_id": master_id,
                "amount": 10_000_000.0,
                "currency": "INR",
                "reference": "MOCK — initial sponsor tranche",
                "executed_by_user_id": uid,
                "executed_at": t0,
                "from_balance_before": None,
                "from_balance_after": None,
                "to_balance_before": 0.0,
                "to_balance_after": 10_000_000.0,
                "notes": "Mock inflow",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
            {
                "transaction_id": tx_w1,
                "deal_id": deal_id,
                "transaction_type": "WATERFALL",
                "from_account_id": master_id,
                "to_account_id": taxes_id,
                "amount": 1_000_000.0,
                "currency": "INR",
                "reference_id": run_id,
                "executed_by_user_id": uid,
                "executed_at": t1,
                "from_balance_before": 10_000_000.0,
                "from_balance_after": 9_000_000.0,
                "to_balance_before": 0.0,
                "to_balance_after": 1_000_000.0,
                "notes": "Mock waterfall — priority 1 → TAXES",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
            {
                "transaction_id": tx_w2,
                "deal_id": deal_id,
                "transaction_type": "WATERFALL",
                "from_account_id": master_id,
                "to_account_id": om_id,
                "amount": 2_000_000.0,
                "currency": "INR",
                "reference_id": run_id,
                "executed_by_user_id": uid,
                "executed_at": t2,
                "from_balance_before": 9_000_000.0,
                "from_balance_after": 7_000_000.0,
                "to_balance_before": 0.0,
                "to_balance_after": 2_000_000.0,
                "notes": "Mock waterfall — priority 2 → OM_EXPENSE",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
            {
                "transaction_id": tx_run,
                "deal_id": deal_id,
                "transaction_type": "WATERFALL_RUN",
                "from_account_id": master_id,
                "to_account_id": None,
                "amount": 3_000_000.0,
                "currency": "INR",
                "reference_id": run_id,
                "executed_by_user_id": uid,
                "executed_at": t3,
                "from_balance_before": 10_000_000.0,
                "from_balance_after": 7_000_000.0,
                "to_balance_before": None,
                "to_balance_after": None,
                "notes": "Mock waterfall run — 2 transfers",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
        ]
    )

    return deal_id


def seed_bundle_beta(db, escrow: dict[str, Any]) -> str:
    """
    Deal B: single INFLOW 2.5M then one WATERFALL 500k to OM_EXPENSE.
    Final: master 2M, OM 500k, TAXES 0, DIST 0.
    """
    now = _now()
    uid = escrow["user_id"]
    deal_id = str(uuid.uuid4())
    master_id = str(uuid.uuid4())
    taxes_id = str(uuid.uuid4())
    om_id = str(uuid.uuid4())
    dist_id = str(uuid.uuid4())

    rules = [
        {"priority": 1, "account_type": "TAXES", "description": "Mock beta — taxes"},
        {"priority": 2, "account_type": "OM_EXPENSE", "description": "Mock beta — O&M"},
        {"priority": 99, "account_type": "DISTRIBUTION", "description": "Mock beta — surplus"},
    ]

    db.deals.insert_one(
        _deal_doc(
            deal_id,
            "MOCK — Bridge tranche (beta)",
            "Second script-seeded deal (smaller movements).",
            uid,
            now,
            rules,
        )
    )

    db.sub_accounts.insert_many(
        [
            _sub(
                master_id,
                deal_id,
                "MASTER",
                "Master Escrow Account",
                is_master=True,
                waterfall_priority=None,
                current_balance=2_000_000.0,
                required_balance=None,
                now=now,
            ),
            _sub(
                taxes_id,
                deal_id,
                "TAXES",
                "Mock beta — Taxes",
                is_master=False,
                waterfall_priority=1,
                current_balance=0.0,
                required_balance=500_000.0,
                now=now,
            ),
            _sub(
                om_id,
                deal_id,
                "OM_EXPENSE",
                "Mock beta — O&M",
                is_master=False,
                waterfall_priority=2,
                current_balance=500_000.0,
                required_balance=1_000_000.0,
                now=now,
            ),
            _sub(
                dist_id,
                deal_id,
                "DISTRIBUTION",
                "Mock beta — Distribution",
                is_master=False,
                waterfall_priority=99,
                current_balance=0.0,
                required_balance=0.0,
                now=now,
            ),
        ]
    )

    run_id = str(uuid.uuid4())
    t0 = now
    t1 = datetime.fromtimestamp(now.timestamp() + 1, tz=timezone.utc)
    t2 = datetime.fromtimestamp(now.timestamp() + 2, tz=timezone.utc)

    db.transactions.insert_many(
        [
            {
                "transaction_id": str(uuid.uuid4()),
                "deal_id": deal_id,
                "transaction_type": "INFLOW",
                "from_account_id": None,
                "to_account_id": master_id,
                "amount": 2_500_000.0,
                "currency": "INR",
                "reference": "MOCK — beta inflow",
                "executed_by_user_id": uid,
                "executed_at": t0,
                "from_balance_before": None,
                "from_balance_after": None,
                "to_balance_before": 0.0,
                "to_balance_after": 2_500_000.0,
                "notes": "Mock inflow (beta)",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
            {
                "transaction_id": str(uuid.uuid4()),
                "deal_id": deal_id,
                "transaction_type": "WATERFALL",
                "from_account_id": master_id,
                "to_account_id": om_id,
                "amount": 500_000.0,
                "currency": "INR",
                "reference_id": run_id,
                "executed_by_user_id": uid,
                "executed_at": t1,
                "from_balance_before": 2_500_000.0,
                "from_balance_after": 2_000_000.0,
                "to_balance_before": 0.0,
                "to_balance_after": 500_000.0,
                "notes": "Mock waterfall — OM_EXPENSE",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
            {
                "transaction_id": str(uuid.uuid4()),
                "deal_id": deal_id,
                "transaction_type": "WATERFALL_RUN",
                "from_account_id": master_id,
                "to_account_id": None,
                "amount": 500_000.0,
                "currency": "INR",
                "reference_id": run_id,
                "executed_by_user_id": uid,
                "executed_at": t2,
                "from_balance_before": 2_500_000.0,
                "from_balance_after": 2_000_000.0,
                "to_balance_before": None,
                "to_balance_after": None,
                "notes": "Mock waterfall run — 1 transfer",
                "mock_flag": MOCK_FLAG,
                "mock_tag": MOCK_TAG,
            },
        ]
    )

    return deal_id


def cmd_seed(db) -> None:
    if db.deals.count_documents({"mock_flag": MOCK_FLAG}) > 0:
        print("Documents with mock_flag=Y already exist. Run: uv run python scripts/mock_deal_data.py cleanup")
        sys.exit(1)

    escrow = _escrow_actor(db)
    ids: list[str] = []
    ids.append(seed_bundle_alpha(db, escrow))
    ids.append(seed_bundle_beta(db, escrow))

    db.users.update_many(
        {"role": {"$in": ["concessionaire", "lenders_rep", "authority"]}},
        {"$addToSet": {"deal_ids": {"$each": ids}}},
    )

    print("Seeded 2 mock deals (mock_flag=Y):")
    for did in ids:
        print(f"  - {did}")
    print("Linked deal_ids to concessionaire / lenders_rep / authority users.")


def cmd_cleanup(db) -> None:
    ids = [d["deal_id"] for d in db.deals.find({"mock_flag": MOCK_FLAG}, {"deal_id": 1})]
    tr = db.transactions.delete_many({"mock_flag": MOCK_FLAG})
    sa = db.sub_accounts.delete_many({"mock_flag": MOCK_FLAG})
    dl = db.deals.delete_many({"mock_flag": MOCK_FLAG})

    if ids:
        db.users.update_many({"deal_ids": {"$in": ids}}, {"$pullAll": {"deal_ids": ids}})

    print(
        f"Removed transactions={tr.deleted_count}, sub_accounts={sa.deleted_count}, deals={dl.deleted_count}; "
        f"pulled {len(ids)} deal id(s) from users where present."
    )


def main() -> None:
    p = argparse.ArgumentParser(description="Seed or remove mock deal graph data.")
    p.add_argument("command", choices=("seed", "cleanup"))
    args = p.parse_args()

    s = get_settings()
    client = MongoClient(s.mongodb_uri)
    db = client[s.mongodb_database]

    if args.command == "seed":
        cmd_seed(db)
    else:
        cmd_cleanup(db)

    client.close()


if __name__ == "__main__":
    main()
