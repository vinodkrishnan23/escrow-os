"""
Withdrawal request lifecycle (Phase 5): submit → approve/reject → execute + SSE.
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from db.mongo import get_db
from deps import deal_accessible, get_current_user, require_roles
from services.notification_service import notify, notify_role

router = APIRouter(tags=["requests"])

PURPOSE_CODES = frozenset({"OM_EXPENSE", "DEBT_SERVICE", "MAINTENANCE", "OTHER"})

PURPOSE_LABELS = {
    "OM_EXPENSE": "O&M Expense",
    "DEBT_SERVICE": "Debt Service",
    "MAINTENANCE": "Maintenance",
    "OTHER": "Other",
}


def _purpose_label(code: str) -> str:
    return PURPOSE_LABELS.get(code, code.replace("_", " ").title())


def _fmt_inr(amount: float) -> str:
    n = int(round(abs(amount)))
    if n < 1000:
        return f"₹{n}"
    s = str(n)[::-1]
    chunks = [s[0:3]]
    s = s[3:]
    while s:
        chunks.append(s[0:2])
        s = s[2:]
    return "₹" + ",".join(c[::-1] for c in reversed(chunks))


def _strip_internal(doc: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in doc.items() if k != "_id"}
    if out.get("invoice_reference") is None and out.get("invoice_url"):
        out["invoice_reference"] = out.pop("invoice_url", None)
    return out


class WithdrawalRequestCreate(BaseModel):
    sub_account_id: str
    amount: float
    purpose_code: str
    purpose_description: str
    invoice_reference: str | None = None


class ApproveRequest(BaseModel):
    comment: str | None = None


class RejectRequest(BaseModel):
    comment: str


@router.get("/api/deals/{deal_id}/requests")
async def list_requests(deal_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    role = user.get("role")
    q: dict[str, Any] = {"deal_id": deal_id}
    if role == "concessionaire":
        q["requested_by_user_id"] = user["user_id"]
    elif role == "lenders_rep":
        q["status"] = "SUBMITTED"
    elif role == "escrow_bank":
        q["status"] = "APPROVED"
    cursor = db.withdrawal_requests.find(q, {"_id": 0}).sort("submitted_at", -1).limit(500)
    return [_strip_internal(r) async for r in cursor]


@router.get("/api/deals/{deal_id}/requests/{request_id}")
async def get_request(deal_id: str, request_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    r = await db.withdrawal_requests.find_one({"deal_id": deal_id, "request_id": request_id})
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if user.get("role") == "concessionaire" and r.get("requested_by_user_id") != user.get("user_id"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only view your own requests")
    return _strip_internal(r)


@router.post("/api/deals/{deal_id}/requests", status_code=status.HTTP_201_CREATED)
async def create_request(
    deal_id: str,
    body: WithdrawalRequestCreate,
    user: dict = Depends(require_roles("concessionaire")),
):
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "ACTIVE":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deal is not active")

    desc = (body.purpose_description or "").strip()
    if len(desc) < 10:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Please provide a more detailed description")

    if body.purpose_code not in PURPOSE_CODES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"purpose_code must be one of: {', '.join(sorted(PURPOSE_CODES))}",
        )
    if body.amount <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Amount must be greater than zero")

    db = get_db()
    acc = await db.sub_accounts.find_one({"deal_id": deal_id, "account_id": body.sub_account_id})
    if not acc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sub-account not found for this deal")
    if acc.get("is_master") or acc.get("account_type") == "MASTER":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot withdraw from this account type")
    if acc.get("account_type") == "DISTRIBUTION":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot withdraw from this account type")

    avail = float(acc.get("current_balance") or 0)
    if body.amount > avail:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Insufficient balance. Available: {_fmt_inr(avail)}, Requested: {_fmt_inr(body.amount)}",
        )

    rid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    inv = (body.invoice_reference or "").strip() or None
    submitter_name = user.get("name") or user.get("email") or "Concessionaire"

    doc: dict[str, Any] = {
        "request_id": rid,
        "deal_id": deal_id,
        "sub_account_id": body.sub_account_id,
        "account_name": acc.get("account_name") or acc.get("account_type") or "Sub-account",
        "account_type": acc.get("account_type"),
        "requested_by_user_id": user["user_id"],
        "requested_by_name": submitter_name,
        "requested_by_role": "concessionaire",
        "amount": float(body.amount),
        "currency": "INR",
        "purpose_code": body.purpose_code,
        "purpose_description": desc,
        "invoice_reference": inv,
        "status": "SUBMITTED",
        "submitted_at": now,
        "reviewed_by_user_id": None,
        "reviewed_at": None,
        "reviewer_comment": None,
        "executed_at": None,
        "transaction_id": None,
    }
    await db.withdrawal_requests.insert_one(doc)

    await db.audit_log.insert_one(
        {
            "action": "WITHDRAWAL_REQUEST_SUBMITTED",
            "actor_user_id": user["user_id"],
            "actor_role": "concessionaire",
            "resource_type": "withdrawal_request",
            "resource_id": rid,
            "deal_id": deal_id,
            "amount": float(body.amount),
            "timestamp": now,
            "created_at": now,
        }
    )

    await notify_role(
        deal_id,
        "lenders_rep",
        {
            "type": "NEW_WITHDRAWAL_REQUEST",
            "message": f"New withdrawal request: {_fmt_inr(body.amount)} for {_purpose_label(body.purpose_code)}",
            "request_id": rid,
            "deal_id": deal_id,
            "amount": body.amount,
            "purpose_code": body.purpose_code,
        },
    )

    created = await db.withdrawal_requests.find_one({"request_id": rid}, {"_id": 0})
    return _strip_internal(created) if created else _strip_internal(doc)


@router.post("/api/deals/{deal_id}/requests/{request_id}/approve")
async def approve_request(
    deal_id: str,
    request_id: str,
    body: ApproveRequest,
    user: dict = Depends(require_roles("lenders_rep")),
):
    await deal_accessible(deal_id, user)
    db = get_db()
    now = datetime.now(timezone.utc)

    req = await db.withdrawal_requests.find_one({"deal_id": deal_id, "request_id": request_id})
    if not req:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if req.get("status") != "SUBMITTED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Request cannot be approved in its current status")

    reviewer = await db.users.find_one({"user_id": user["user_id"]}, {"name": 1})
    reviewed_by_name = (reviewer or {}).get("name") or user.get("email") or "Lenders Representative"
    comment_val = (body.comment or "").strip() or None

    res = await db.withdrawal_requests.update_one(
        {
            "deal_id": deal_id,
            "request_id": request_id,
            "status": "SUBMITTED",
        },
        {
            "$set": {
                "status": "APPROVED",
                "reviewed_by_user_id": user["user_id"],
                "reviewed_by_name": reviewed_by_name,
                "reviewed_at": now,
                "reviewer_comment": comment_val,
            }
        },
    )
    if res.matched_count == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Request cannot be approved in its current status")

    amt = float(req["amount"])
    await db.audit_log.insert_one(
        {
            "action": "WITHDRAWAL_REQUEST_APPROVED",
            "actor_user_id": user["user_id"],
            "actor_role": "lenders_rep",
            "resource_type": "withdrawal_request",
            "resource_id": request_id,
            "deal_id": deal_id,
            "amount": amt,
            "timestamp": now,
            "created_at": now,
        }
    )

    updated = await db.withdrawal_requests.find_one({"deal_id": deal_id, "request_id": request_id}, {"_id": 0})
    assert updated is not None

    await notify(
        str(req["requested_by_user_id"]),
        {
            "type": "REQUEST_APPROVED",
            "message": f"Your request for {_fmt_inr(amt)} has been approved",
            "request_id": request_id,
            "deal_id": deal_id,
        },
    )
    await notify_role(
        deal_id,
        "escrow_bank",
        {
            "type": "REQUEST_READY_FOR_EXECUTION",
            "message": f"Withdrawal request {_fmt_inr(amt)} approved — ready to execute",
            "request_id": request_id,
            "deal_id": deal_id,
        },
    )

    return _strip_internal(updated)


@router.post("/api/deals/{deal_id}/requests/{request_id}/reject")
async def reject_request(
    deal_id: str,
    request_id: str,
    body: RejectRequest,
    user: dict = Depends(require_roles("lenders_rep")),
):
    await deal_accessible(deal_id, user)
    comment = (body.comment or "").strip()
    if not comment:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Rejection reason is required")

    db = get_db()
    now = datetime.now(timezone.utc)

    req = await db.withdrawal_requests.find_one({"deal_id": deal_id, "request_id": request_id})
    if not req:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if req.get("status") != "SUBMITTED":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Request cannot be rejected in its current status")

    reviewer = await db.users.find_one({"user_id": user["user_id"]}, {"name": 1})
    reviewed_by_name = (reviewer or {}).get("name") or user.get("email") or "Lenders Representative"

    res = await db.withdrawal_requests.update_one(
        {
            "deal_id": deal_id,
            "request_id": request_id,
            "status": "SUBMITTED",
        },
        {
            "$set": {
                "status": "REJECTED",
                "reviewed_by_user_id": user["user_id"],
                "reviewed_by_name": reviewed_by_name,
                "reviewed_at": now,
                "reviewer_comment": comment,
            }
        },
    )
    if res.matched_count == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Request cannot be rejected in its current status")

    amt = float(req["amount"])
    await db.audit_log.insert_one(
        {
            "action": "WITHDRAWAL_REQUEST_REJECTED",
            "actor_user_id": user["user_id"],
            "actor_role": "lenders_rep",
            "resource_type": "withdrawal_request",
            "resource_id": request_id,
            "deal_id": deal_id,
            "amount": amt,
            "comment": comment,
            "timestamp": now,
            "created_at": now,
        }
    )

    updated = await db.withdrawal_requests.find_one({"deal_id": deal_id, "request_id": request_id}, {"_id": 0})
    assert updated is not None

    await notify(
        str(req["requested_by_user_id"]),
        {
            "type": "REQUEST_REJECTED",
            "message": f"Your request for {_fmt_inr(amt)} was rejected: {comment}",
            "request_id": request_id,
            "deal_id": deal_id,
            "comment": comment,
        },
    )

    return _strip_internal(updated)


@router.post("/api/deals/{deal_id}/requests/{request_id}/execute")
async def execute_request(
    deal_id: str,
    request_id: str,
    user: dict = Depends(require_roles("escrow_bank")),
):
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "ACTIVE":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deal is not active")

    db = get_db()
    client = db.client
    now = datetime.now(timezone.utc)

    tid: str | None = None
    balance_after = 0.0
    amt = 0.0
    submitter_id: str | None = None

    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                req_db = await db.withdrawal_requests.find_one(
                    {"deal_id": deal_id, "request_id": request_id},
                    session=session,
                )
                if not req_db:
                    raise ValueError("NOT_FOUND")
                if req_db.get("status") != "APPROVED":
                    raise ValueError("NOT_APPROVED")
                amt = float(req_db["amount"])
                submitter_id = str(req_db["requested_by_user_id"])

                acc = await db.sub_accounts.find_one(
                    {"deal_id": deal_id, "account_id": req_db["sub_account_id"]},
                    session=session,
                )
                if not acc:
                    raise ValueError("NO_ACCOUNT")
                balance_before = float(acc.get("current_balance") or 0)
                if balance_before < amt:
                    raise ValueError(("INSUFFICIENT", balance_before, amt))

                ures = await db.sub_accounts.update_one(
                    {
                        "_id": acc["_id"],
                        "deal_id": deal_id,
                        "current_balance": {"$gte": amt},
                    },
                    {"$inc": {"current_balance": -amt}, "$set": {"last_updated": now}},
                    session=session,
                )
                if ures.modified_count != 1:
                    raise ValueError("CONCURRENT")

                balance_after = balance_before - amt
                tid = str(uuid.uuid4())
                notes = str(req_db.get("purpose_description") or "")

                await db.transactions.insert_one(
                    {
                        "transaction_id": tid,
                        "deal_id": deal_id,
                        "transaction_type": "WITHDRAWAL",
                        "from_account_id": req_db["sub_account_id"],
                        "to_account_id": None,
                        "amount": amt,
                        "currency": "INR",
                        "reference_id": request_id,
                        "executed_by_user_id": user["user_id"],
                        "executed_at": now,
                        "from_balance_before": balance_before,
                        "from_balance_after": balance_after,
                        "to_balance_before": None,
                        "to_balance_after": None,
                        "notes": notes,
                    },
                    session=session,
                )
                await db.withdrawal_requests.update_one(
                    {"_id": req_db["_id"]},
                    {
                        "$set": {
                            "status": "EXECUTED",
                            "executed_at": now,
                            "transaction_id": tid,
                        }
                    },
                    session=session,
                )
                await db.audit_log.insert_one(
                    {
                        "action": "WITHDRAWAL_REQUEST_EXECUTED",
                        "actor_user_id": user["user_id"],
                        "actor_role": "escrow_bank",
                        "resource_type": "withdrawal_request",
                        "resource_id": request_id,
                        "deal_id": deal_id,
                        "amount": amt,
                        "transaction_id": tid,
                        "timestamp": now,
                        "created_at": now,
                    },
                    session=session,
                )
    except ValueError as e:
        arg = e.args[0] if e.args else None
        if arg == "NOT_FOUND":
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found") from e
        if arg == "NOT_APPROVED":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Request must be approved before execution") from e
        if arg == "NO_ACCOUNT":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Sub-account not found") from e
        if isinstance(arg, tuple) and arg[0] == "INSUFFICIENT":
            _, b, a = arg
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Insufficient balance at time of execution. Available: {_fmt_inr(b)}, Required: {_fmt_inr(a)}",
            ) from e
        if arg == "CONCURRENT":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Balance changed during execution; refresh accounts and try again",
            ) from e
        raise

    if not tid or not submitter_id:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Execution incomplete")

    await notify(
        submitter_id,
        {
            "type": "PAYMENT_EXECUTED",
            "message": f"Payment of {_fmt_inr(amt)} has been executed",
            "request_id": request_id,
            "transaction_id": tid,
            "amount": amt,
            "deal_id": deal_id,
        },
    )

    return {
        "request_id": request_id,
        "transaction_id": tid,
        "status": "EXECUTED",
        "amount": amt,
        "new_balance": balance_after,
    }
