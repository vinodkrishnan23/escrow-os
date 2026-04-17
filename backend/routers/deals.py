import copy
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from db.mongo import get_db
from deps import deal_accessible, get_current_user, require_roles
from services.compliance_scheduler import register_deal_compliance_jobs
from services.deal_delete_service import purge_deal_cascade
from services.extraction_service import merge_extraction_patch, validate_extraction_draft_for_approval
from services.notification_service import broadcast_deal_live

router = APIRouter(prefix="/api/deals", tags=["deals"])

_PARTY_ROLES = ("concessionaire", "lenders_rep", "authority")


async def _grant_party_deal_access(db, deal_id: str) -> None:
    """MVP: all party-role users may access this deal (demo-friendly; replace with invitations in production)."""
    await db.users.update_many(
        {"role": {"$in": list(_PARTY_ROLES)}},
        {"$addToSet": {"deal_ids": deal_id}},
    )


class CreateDealBody(BaseModel):
    deal_name: str
    description: str | None = None


def _normalize_account_type(raw: str) -> str:
    u = (raw or "").upper().replace(" ", "_").replace("-", "_")
    allowed = {
        "TAXES",
        "AUTHORITY_PAYMENT",
        "SENIOR_DEBT_SERVICE",
        "MAJOR_MAINTENANCE_RESERVE",
        "DEBT_SERVICE_RESERVE",
        "OM_EXPENSE",
        "DISTRIBUTION",
    }
    if u in allowed:
        return u
    if "TAX" in u:
        return "TAXES"
    if "AUTHORITY" in u or "CONCESSION" in u and "FEE" in u:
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


def _ensure_party_keys(parties: dict) -> dict:
    out = copy.deepcopy(parties) if parties else {}
    for role in ("concessionaire", "lenders_representative", "escrow_bank", "authority"):
        p = out.get(role)
        if not isinstance(p, dict):
            p = {}
        p.setdefault("name", None)
        p.setdefault("registered_address", None)
        p.setdefault("hereinafter", None)
        out[role] = p
    return out


async def _audit(deal_id: str, user_id: str, action: str, after: dict) -> None:
    db = get_db()
    await db.audit_log.insert_one(
        {
            "deal_id": deal_id,
            "actor_user_id": user_id,
            "action": action,
            "after_state": after,
            "created_at": datetime.now(timezone.utc),
        }
    )


@router.get("")
async def list_deals(user: dict = Depends(get_current_user)):
    db = get_db()
    if user.get("role") == "escrow_bank":
        cursor = db.deals.find({}, {"_id": 0})
    else:
        ids = user.get("deal_ids") or []
        cursor = db.deals.find({"deal_id": {"$in": ids}}, {"_id": 0})
    return [d async for d in cursor]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_deal(
    body: CreateDealBody,
    user: dict = Depends(require_roles("escrow_bank")),
):
    db = get_db()
    deal_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    doc = {
        "deal_id": deal_id,
        "deal_name": body.deal_name,
        "description": body.description,
        "status": "DRAFT",
        "contract_pdf_url": "",
        "ingested_at": None,
        "activated_at": None,
        "parties": {},
        "key_dates": {},
        "project": {},
        "waterfall_rules": [],
        "cure_periods": {},
        "notification_rules": {},
        "extraction_draft": None,
        "extraction_review_status": None,
        "extraction_confidence": None,
        "created_at": now,
        "created_by": user["user_id"],
    }
    await db.deals.insert_one(doc)
    await _audit(deal_id, user["user_id"], "deal_created", {"deal_name": body.deal_name})
    return {"deal_id": deal_id, "deal_name": body.deal_name, "status": "DRAFT"}


@router.get("/{deal_id}")
async def get_deal(deal_id: str, user: dict = Depends(get_current_user)):
    deal = await deal_accessible(deal_id, user)
    deal.pop("_id", None)
    return deal


@router.delete("/{deal_id}")
async def delete_deal(deal_id: str, user: dict = Depends(require_roles("escrow_bank"))):
    """Permanently remove the deal and all related MongoDB documents (chunks, accounts, audit, etc.)."""
    await deal_accessible(deal_id, user)
    removed = await purge_deal_cascade(deal_id)
    if removed.get("deals", 0) < 1:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Deal not found")
    return {"ok": True, "deal_id": deal_id, "removed": removed}


@router.patch("/{deal_id}")
async def patch_deal(
    deal_id: str,
    body: dict[str, Any],
    user: dict = Depends(require_roles("escrow_bank")),
):
    await deal_accessible(deal_id, user)
    db = get_db()
    allowed = {"deal_name", "description"}
    updates = {k: v for k, v in body.items() if k in allowed}
    if updates:
        await db.deals.update_one({"deal_id": deal_id}, {"$set": updates})
    return await get_deal(deal_id, user)


@router.get("/{deal_id}/status")
async def deal_status(deal_id: str, user: dict = Depends(get_current_user)):
    deal = await deal_accessible(deal_id, user)
    return {
        "status": deal.get("status"),
        "ingested_at": deal.get("ingested_at"),
        "extraction_review_status": deal.get("extraction_review_status"),
        "activated_at": deal.get("activated_at"),
    }


@router.get("/{deal_id}/extraction")
async def get_extraction(deal_id: str, user: dict = Depends(require_roles("escrow_bank"))):
    deal = await deal_accessible(deal_id, user)
    return {
        "extraction_draft": deal.get("extraction_draft"),
        "extraction_review_status": deal.get("extraction_review_status"),
    }


@router.patch("/{deal_id}/extraction")
async def patch_extraction(
    deal_id: str,
    body: dict[str, Any],
    user: dict = Depends(require_roles("escrow_bank")),
):
    deal = await deal_accessible(deal_id, user)
    merged = merge_extraction_patch(deal.get("extraction_draft") or {}, body)
    db = get_db()
    await db.deals.update_one(
        {"deal_id": deal_id},
        {"$set": {"extraction_draft": merged, "extraction_review_status": "REVIEWED"}},
    )
    return {"extraction_draft": merged}


@router.post("/{deal_id}/extraction/validate")
async def validate_extraction_draft(
    deal_id: str,
    body: dict[str, Any],
    user: dict = Depends(require_roles("escrow_bank")),
):
    """Validate a draft payload (e.g. in-progress edits) without persisting."""
    await deal_accessible(deal_id, user)
    errors = validate_extraction_draft_for_approval(body)
    return {"errors": errors, "ok": len(errors) == 0}


@router.get("/{deal_id}/chunks")
async def list_chunks(deal_id: str, user: dict = Depends(require_roles("escrow_bank"))):
    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = db.chunks.find({"deal_id": deal_id}, {"embedding": 0, "_id": 0})
    return [c async for c in cursor]


@router.post("/{deal_id}/extraction/approve")
async def approve_extraction(deal_id: str, user: dict = Depends(require_roles("escrow_bank"))):
    deal = await deal_accessible(deal_id, user)
    draft = deal.get("extraction_draft")
    if not draft:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No extraction draft")
    approval_errors = validate_extraction_draft_for_approval(draft)
    if approval_errors:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=approval_errors)
    clean = copy.deepcopy(draft)
    clean.pop("extraction_confidence", None)
    clean.pop("field_signoffs", None)
    parties = _ensure_party_keys(clean.get("parties") or {})
    rules = clean.get("waterfall_rules") or []
    if not isinstance(rules, list):
        rules = []

    db = get_db()
    client = db.client
    now = datetime.now(timezone.utc)

    async def _approve_writes(session) -> int:
        await db.deals.update_one(
            {"deal_id": deal_id},
            {
                "$set": {
                    "parties": parties,
                    "key_dates": clean.get("key_dates") or {},
                    "project": clean.get("project") or {},
                    "waterfall_rules": rules,
                    "cure_periods": clean.get("cure_periods") or {},
                    "notification_rules": clean.get("notification_rules") or {},
                    "extraction_review_status": "APPROVED",
                    "status": "PENDING_ACTIVATION",
                }
            },
            session=session,
        )
        await db.sub_accounts.delete_many({"deal_id": deal_id}, session=session)
        master_id = str(uuid.uuid4())
        await db.sub_accounts.insert_one(
            {
                "account_id": master_id,
                "deal_id": deal_id,
                "account_type": "MASTER",
                "account_name": "Master Escrow Account",
                "waterfall_priority": None,
                "currency": (clean.get("project") or {}).get("currency") or "INR",
                "current_balance": 0.0,
                "required_balance": None,
                "last_updated": now,
                "bank_account_number": None,
                "is_master": True,
            },
            session=session,
        )
        # One ledger sub-account per normalized account_type. Extraction often emits several
        # waterfall_rules (different priorities / contract clauses) that map to the same type;
        # inserting one row per rule used to create duplicate UUIDs and duplicate-looking names.
        type_meta: dict[str, dict[str, Any]] = {}
        for r in rules:
            if not isinstance(r, dict):
                continue
            raw_type = str(r.get("account_type", "OM_EXPENSE") or "")
            if raw_type.strip().upper() in ("MASTER", "MASTER_ESCROW"):
                continue
            at = _normalize_account_type(raw_type)
            pr = int(r.get("priority") or 99)
            desc = (str(r.get("description") or "").strip() or at) or at
            if at not in type_meta:
                type_meta[at] = {"min_pr": pr, "name": desc}
            else:
                meta = type_meta[at]
                if pr < meta["min_pr"]:
                    meta["min_pr"] = pr
                    meta["name"] = desc
                elif pr == meta["min_pr"] and len(desc) > len(str(meta["name"])):
                    meta["name"] = desc

        n = 1
        for at, meta in sorted(type_meta.items(), key=lambda x: (x[1]["min_pr"], x[0])):
            await db.sub_accounts.insert_one(
                {
                    "account_id": str(uuid.uuid4()),
                    "deal_id": deal_id,
                    "account_type": at,
                    "account_name": meta["name"],
                    "waterfall_priority": int(meta["min_pr"]),
                    "currency": (clean.get("project") or {}).get("currency") or "INR",
                    "current_balance": 0.0,
                    "required_balance": None,
                    "last_updated": now,
                    "bank_account_number": None,
                    "is_master": False,
                },
                session=session,
            )
            n += 1
        return n

    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                created = await _approve_writes(session)
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning("Transaction fallback (non-replica Mongo?): %s", e)
        created = await _approve_writes(None)

    await _grant_party_deal_access(db, deal_id)
    await _audit(deal_id, user["user_id"], "extraction_approved", {"sub_accounts": created})
    return {"status": "PENDING_ACTIVATION", "sub_accounts_created": created}


@router.post("/{deal_id}/activate")
async def activate_deal(deal_id: str, user: dict = Depends(require_roles("escrow_bank"))):
    deal = await deal_accessible(deal_id, user)
    if deal.get("extraction_review_status") != "APPROVED":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Activation requires extraction_review_status == APPROVED",
        )
    db = get_db()
    if deal.get("status") == "ACTIVE":
        await _grant_party_deal_access(db, deal_id)
        at = deal.get("activated_at")
        at_s = at.isoformat() if hasattr(at, "isoformat") else (str(at) if at is not None else "")
        return {"status": "ACTIVE", "activated_at": at_s, "already_active": True}
    now = datetime.now(timezone.utc)
    name = deal.get("deal_name", deal_id)
    await db.deals.update_one(
        {"deal_id": deal_id},
        {"$set": {"status": "ACTIVE", "activated_at": now}},
    )
    await _grant_party_deal_access(db, deal_id)
    register_deal_compliance_jobs(deal_id)
    await broadcast_deal_live(deal_id, name)
    await _audit(deal_id, user["user_id"], "deal_activated", {"status": "ACTIVE", "activated_at": now.isoformat()})
    return {"status": "ACTIVE", "activated_at": now.isoformat()}
