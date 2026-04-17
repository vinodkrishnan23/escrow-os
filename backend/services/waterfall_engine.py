"""
Waterfall preview (read-only) and execute (MongoDB transaction) per Phase 4 spec.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

from db.mongo import get_db

# run_id -> (deal_id, expiry_monotonic)
_preview_run_ttl_sec = 900.0
_preview_runs: dict[str, tuple[str, float]] = {}


def _normalize_rule_account_type(raw: str) -> str:
    u = (raw or "").upper().replace(" ", "_").replace("-", "_")
    allowed = {
        "TAXES",
        "AUTHORITY_PAYMENT",
        "SENIOR_DEBT_SERVICE",
        "MAJOR_MAINTENANCE_RESERVE",
        "MAJOR_MAINTENANCE",
        "DEBT_SERVICE_RESERVE",
        "OM_EXPENSE",
        "DISTRIBUTION",
        "MASTER",
    }
    if u in allowed:
        return u
    if "TAX" in u:
        return "TAXES"
    if "AUTHORITY" in u:
        return "AUTHORITY_PAYMENT"
    if "SENIOR" in u or ("DEBT" in u and "SERVICE" in u and "RESERVE" not in u):
        return "SENIOR_DEBT_SERVICE"
    if "MAINTENANCE" in u and "RESERVE" in u:
        return "MAJOR_MAINTENANCE_RESERVE"
    if "DSRA" in u or "DEBT_SERVICE_RESERVE" in u:
        return "DEBT_SERVICE_RESERVE"
    if "DISTRIBUTION" in u or "SURPLUS" in u:
        return "DISTRIBUTION"
    return "OM_EXPENSE"


def _prune_preview_runs() -> None:
    now = time.monotonic()
    dead = [k for k, (_, exp) in _preview_runs.items() if exp < now]
    for k in dead:
        _preview_runs.pop(k, None)


def register_preview_run(run_id: str, deal_id: str) -> None:
    _prune_preview_runs()
    _preview_runs[run_id] = (deal_id, time.monotonic() + _preview_run_ttl_sec)


def validate_preview_run(run_id: str, deal_id: str) -> bool:
    _prune_preview_runs()
    row = _preview_runs.get(run_id)
    if not row:
        return False
    d, exp = row
    return d == deal_id and exp >= time.monotonic()


def consume_preview_run(run_id: str, deal_id: str) -> bool:
    """Atomically remove run_id if valid for deal. Returns True if consumed."""
    _prune_preview_runs()
    row = _preview_runs.get(run_id)
    if not row:
        return False
    d, exp = row
    if d != deal_id or exp < time.monotonic():
        return False
    _preview_runs.pop(run_id, None)
    return True


def _accounts_by_type(accounts: list[dict]) -> tuple[dict | None, dict[str, dict]]:
    master: dict | None = None
    by_type: dict[str, dict] = {}
    for a in accounts:
        if a.get("is_master") or a.get("account_type") == "MASTER":
            master = a
        else:
            at = str(a.get("account_type") or "")
            if at:
                by_type[at] = a
    return master, by_type


def _ensure_distribution_rule(rules: list[dict[str, Any]], by_type: dict[str, dict]) -> list[dict[str, Any]]:
    """Append DISTRIBUTION as final surplus bucket if sub-account exists but rule is missing."""
    if "DISTRIBUTION" not in by_type:
        return rules
    if any(r.get("account_type") == "DISTRIBUTION" for r in rules):
        return rules
    max_p = max((int(r.get("priority") or 0) for r in rules), default=0)
    return [*rules, {"priority": max_p + 1, "account_type": "DISTRIBUTION"}]


def _order_rules_distribution_last(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Process contractual priorities first; DISTRIBUTION (surplus) always last."""
    non = [r for r in rules if r.get("account_type") != "DISTRIBUTION"]
    dist = [r for r in rules if r.get("account_type") == "DISTRIBUTION"]
    non.sort(key=lambda x: int(x.get("priority") or 999))
    dist.sort(key=lambda x: int(x.get("priority") or 999))
    return non + dist


def _rules_from_deal(deal: dict, accounts: list[dict]) -> list[dict[str, Any]]:
    raw = deal.get("waterfall_rules") or []
    if isinstance(raw, list) and len(raw) > 0:
        rules: list[dict[str, Any]] = []
        for r in raw:
            if not isinstance(r, dict):
                continue
            at = _normalize_rule_account_type(str(r.get("account_type", "")))
            if at == "MASTER":
                continue
            rules.append(
                {
                    "priority": int(r.get("priority") or 999),
                    "account_type": at,
                }
            )
        rules.sort(key=lambda x: x["priority"])
        return rules
    subs = [a for a in accounts if not a.get("is_master") and a.get("account_type") != "MASTER"]
    subs.sort(key=lambda a: (int(a.get("waterfall_priority") or 999), str(a.get("account_type"))))
    return [
        {"priority": int(s.get("waterfall_priority") or i + 1), "account_type": str(s.get("account_type"))}
        for i, s in enumerate(subs)
    ]


def compute_waterfall_allocations(deal: dict, accounts: list[dict]) -> dict[str, Any]:
    master, by_type = _accounts_by_type(accounts)
    if not master:
        raise ValueError("No master account for this deal")

    master_bal = float(master.get("current_balance") or 0)
    available_funds = master_bal
    rules = _order_rules_distribution_last(_ensure_distribution_rule(_rules_from_deal(deal, accounts), by_type))

    # Simulate balances as we walk the priority list so multiple rules that share the same
    # sub-account (same account_type → same ledger) do not each re-use the stale opening balance.
    running_by_id: dict[str, float] = {}
    for a in accounts:
        aid = a.get("account_id")
        if aid:
            running_by_id[str(aid)] = float(a.get("current_balance") or 0)

    allocations: list[dict[str, Any]] = []
    shortfalls: list[str] = []

    for rule in rules:
        at = rule["account_type"]
        account = by_type.get(at)
        if not account:
            raise ValueError(f"No sub-account for waterfall rule account_type={at}")

        aid = str(account.get("account_id") or "")
        if not aid:
            raise ValueError(f"Sub-account missing account_id for account_type={at}")

        required = float(account.get("required_balance") or 0)
        current = running_by_id.get(aid, 0.0)

        if at == "DISTRIBUTION":
            # Surplus: sweep all remaining master funds into distribution (required may be ₹0).
            transfer = round(max(0.0, available_funds), 2)
            shortfall_amount = 0.0
            has_shortfall = False
            rem_shortfall = 0.0
        else:
            shortfall_amount = max(0.0, required - current)
            transfer = min(available_funds, shortfall_amount)
            has_shortfall = shortfall_amount > 0 and transfer < shortfall_amount
            rem_shortfall = (shortfall_amount - transfer) if has_shortfall else 0.0

        available_funds -= transfer
        running_by_id[aid] = current + transfer

        allocations.append(
            {
                "priority": rule["priority"],
                "account_type": at,
                "account_name": account.get("account_name") or at,
                "account_id": account.get("account_id"),
                "required_balance": required,
                "current_balance": round(current, 2),
                "transfer_amount": round(transfer, 2),
                "balance_after": round(running_by_id[aid], 2),
                "has_shortfall": has_shortfall,
                "shortfall_amount": round(rem_shortfall, 2),
            }
        )
        if has_shortfall:
            shortfalls.append(at)

    total_allocated = round(master_bal - available_funds, 2)
    return {
        "master_balance_before": round(master_bal, 2),
        "master_balance_after": round(available_funds, 2),
        "total_allocated": total_allocated,
        "allocations": allocations,
        "shortfalls": shortfalls,
    }


async def preview_waterfall(deal_id: str, deal: dict | None = None) -> dict[str, Any]:
    db = get_db()
    if deal is None:
        deal = await db.deals.find_one({"deal_id": deal_id})
        if not deal:
            raise ValueError("Deal not found")
    accounts = await db.sub_accounts.find({"deal_id": deal_id}).to_list(length=200)
    base = compute_waterfall_allocations(deal, accounts)
    run_id = str(uuid.uuid4())
    register_preview_run(run_id, deal_id)
    return {"run_id": run_id, **base}


async def execute_waterfall(deal_id: str, user_id: str, run_id: str) -> dict[str, Any]:
    rid = str(run_id or "").strip()
    if not rid:
        raise ValueError("run_id is required")
    if not consume_preview_run(rid, deal_id):
        raise ValueError("Invalid or expired preview run_id — run Preview Waterfall again")

    db = get_db()
    client = db.client
    now = datetime.now(timezone.utc)

    async with await client.start_session() as session:
        async with session.start_transaction():
            deal = await db.deals.find_one({"deal_id": deal_id}, session=session)
            if not deal:
                raise ValueError("Deal not found")
            if deal.get("status") != "ACTIVE":
                raise ValueError("Deal must be ACTIVE")

            accounts = await db.sub_accounts.find({"deal_id": deal_id}, session=session).to_list(length=200)
            plan = compute_waterfall_allocations(deal, accounts)
            total_allocated = float(plan["total_allocated"])
            allocations = plan["allocations"]

            master = next((a for a in accounts if a.get("is_master") or a.get("account_type") == "MASTER"), None)
            if not master:
                raise ValueError("No master account")
            master_id = master["account_id"]
            master_start = float(master.get("current_balance") or 0)
            if master_start + 1e-9 < total_allocated:
                raise ValueError("Insufficient master balance for this waterfall run")

            running_master = master_start
            tid_lines: list[str] = []

            for row in allocations:
                transfer = float(row["transfer_amount"])
                if transfer <= 0:
                    continue
                aid = row["account_id"]
                sub = await db.sub_accounts.find_one(
                    {"deal_id": deal_id, "account_id": aid},
                    session=session,
                )
                if not sub:
                    raise ValueError(f"Sub-account missing: {aid}")
                to_before = float(sub.get("current_balance") or 0)
                from_before = running_master
                running_master -= transfer
                from_after = running_master
                to_after = to_before + transfer

                ures = await db.sub_accounts.update_one(
                    {"_id": sub["_id"], "deal_id": deal_id, "current_balance": to_before},
                    {"$inc": {"current_balance": transfer}, "$set": {"last_updated": now}},
                    session=session,
                )
                if ures.modified_count != 1:
                    raise RuntimeError("CONCURRENT_SUB_UPDATE")

                wtid = str(uuid.uuid4())
                tid_lines.append(wtid)
                await db.transactions.insert_one(
                    {
                        "transaction_id": wtid,
                        "deal_id": deal_id,
                        "transaction_type": "WATERFALL",
                        "from_account_id": master_id,
                        "to_account_id": aid,
                        "amount": transfer,
                        "currency": sub.get("currency") or "INR",
                        "reference_id": rid,
                        "executed_by_user_id": user_id,
                        "executed_at": now,
                        "from_balance_before": from_before,
                        "from_balance_after": from_after,
                        "to_balance_before": to_before,
                        "to_balance_after": to_after,
                        "notes": f"Waterfall priority {row['priority']} — {row['account_name']}",
                    },
                    session=session,
                )

            mres = await db.sub_accounts.update_one(
                {"_id": master["_id"], "deal_id": deal_id, "current_balance": master_start},
                {"$inc": {"current_balance": -total_allocated}, "$set": {"last_updated": now}},
                session=session,
            )
            if mres.modified_count != 1:
                raise RuntimeError("CONCURRENT_MASTER_UPDATE")

            master_after = master_start - total_allocated
            summary_tid = str(uuid.uuid4())
            await db.transactions.insert_one(
                {
                    "transaction_id": summary_tid,
                    "deal_id": deal_id,
                    "transaction_type": "WATERFALL_RUN",
                    "from_account_id": master_id,
                    "to_account_id": None,
                    "amount": total_allocated,
                    "currency": master.get("currency") or "INR",
                    "reference_id": rid,
                    "executed_by_user_id": user_id,
                    "executed_at": now,
                    "from_balance_before": master_start,
                    "from_balance_after": master_after,
                    "to_balance_before": None,
                    "to_balance_after": None,
                    "notes": f"Waterfall run — {len([a for a in allocations if float(a['transfer_amount']) > 0])} transfers",
                },
                session=session,
            )

            await db.audit_log.insert_one(
                {
                    "deal_id": deal_id,
                    "action": "WATERFALL_EXECUTED",
                    "actor_user_id": user_id,
                    "actor_role": "escrow_bank",
                    "run_id": rid,
                    "total_allocated": total_allocated,
                    "accounts_funded": len([a for a in allocations if float(a["transfer_amount"]) > 0]),
                    "timestamp": now,
                    "created_at": now,
                },
                session=session,
            )

    return {
        "run_id": rid,
        "status": "EXECUTED",
        "total_allocated": total_allocated,
        "allocations": allocations,
        "master_balance_after": round(master_start - total_allocated, 2),
        "shortfalls": plan["shortfalls"],
        "master_balance_before": plan["master_balance_before"],
    }
