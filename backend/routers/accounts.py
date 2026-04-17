import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, Field

from db.mongo import get_db
from deps import deal_accessible, get_current_user, require_roles

router = APIRouter(tags=["accounts"])


class DepositRequest(BaseModel):
    amount: float
    reference: str = "Manual deposit"


class AccountBalanceUpdate(BaseModel):
    account_id: str
    required_balance: float | None = Field(None, description="Target required balance in deal currency")


@router.patch("/api/deals/{deal_id}/accounts/bulk-update")
async def bulk_update_required_balances(
    deal_id: str,
    updates: Annotated[list[AccountBalanceUpdate], Body()],
    user: dict = Depends(require_roles("escrow_bank")),
):
    """
    Set required_balance on sub-accounts (excludes MASTER and DISTRIBUTION — those stay 0).
    Deal must be PENDING_ACTIVATION (after extraction approve, before Go Live).
    """
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "PENDING_ACTIVATION":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Deal must be PENDING_ACTIVATION to configure required balances",
        )
    db = get_db()
    for update in updates:
        acc = await db.sub_accounts.find_one({"deal_id": deal_id, "account_id": update.account_id})
        if not acc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                f"Sub-account not found: {update.account_id}",
            )
        if acc.get("is_master") or acc.get("account_type") == "DISTRIBUTION":
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "MASTER and DISTRIBUTION required balances are fixed at 0 — omit them from the payload",
            )
        await db.sub_accounts.update_one(
            {"account_id": update.account_id, "deal_id": deal_id},
            {"$set": {"required_balance": update.required_balance}},
        )
    await db.sub_accounts.update_many(
        {"deal_id": deal_id, "$or": [{"is_master": True}, {"account_type": "DISTRIBUTION"}]},
        {"$set": {"required_balance": 0.0}},
    )
    return {"updated": len(updates)}


@router.get("/api/deals/{deal_id}/accounts")
async def list_accounts(deal_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = db.sub_accounts.find({"deal_id": deal_id}, {"_id": 0})
    return [a async for a in cursor]


@router.get("/api/deals/{deal_id}/accounts/transactions/recent")
async def recent_deal_transactions(
    deal_id: str,
    user: dict = Depends(get_current_user),
    limit: int = 10,
):
    """Last N ledger rows for the deal (all accounts), for the Accounts dashboard."""
    await deal_accessible(deal_id, user)
    db = get_db()
    lim = max(1, min(limit, 50))
    cursor = db.transactions.find({"deal_id": deal_id}, {"_id": 0}).sort("executed_at", -1).limit(lim)
    return [t async for t in cursor]


@router.get("/api/deals/{deal_id}/accounts/{account_id}")
async def get_account(deal_id: str, account_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    acc = await db.sub_accounts.find_one({"deal_id": deal_id, "account_id": account_id}, {"_id": 0})
    if not acc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return acc


@router.post("/api/deals/{deal_id}/accounts/{account_id}/deposit")
async def deposit(
    deal_id: str,
    account_id: str,
    body: DepositRequest,
    user: dict = Depends(require_roles("escrow_bank")),
):
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "ACTIVE":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deal must be ACTIVE")
    if body.amount <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Amount must be greater than zero")

    db = get_db()
    acc = await db.sub_accounts.find_one({"deal_id": deal_id, "account_id": account_id})
    if not acc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Account not found for this deal")
    if acc.get("account_type") != "MASTER" and not acc.get("is_master"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Can only deposit to master account")

    client = db.client
    now = datetime.now(timezone.utc)
    tid = str(uuid.uuid4())
    ref = (body.reference or "Manual deposit").strip() or "Manual deposit"
    balance_after = 0.0

    try:
        async with await client.start_session() as session:
            async with session.start_transaction():
                acc_tx = await db.sub_accounts.find_one(
                    {"deal_id": deal_id, "account_id": account_id},
                    session=session,
                )
                if not acc_tx or (acc_tx.get("account_type") != "MASTER" and not acc_tx.get("is_master")):
                    raise HTTPException(status.HTTP_400_BAD_REQUEST, "Can only deposit to master account")
                balance_before = float(acc_tx.get("current_balance") or 0)
                balance_after = balance_before + float(body.amount)

                await db.sub_accounts.update_one(
                    {"_id": acc_tx["_id"], "deal_id": deal_id},
                    {
                        "$inc": {"current_balance": float(body.amount)},
                        "$set": {"last_updated": now},
                    },
                    session=session,
                )
                await db.transactions.insert_one(
                    {
                        "transaction_id": tid,
                        "deal_id": deal_id,
                        "transaction_type": "INFLOW",
                        "from_account_id": None,
                        "to_account_id": account_id,
                        "amount": float(body.amount),
                        "currency": "INR",
                        "reference": ref,
                        "executed_by_user_id": user["user_id"],
                        "executed_at": now,
                        "from_balance_before": None,
                        "from_balance_after": None,
                        "to_balance_before": balance_before,
                        "to_balance_after": balance_after,
                        "notes": f"Simulated inflow — {ref}",
                    },
                    session=session,
                )
                await db.audit_log.insert_one(
                    {
                        "deal_id": deal_id,
                        "action": "MASTER_ACCOUNT_DEPOSIT",
                        "actor_user_id": user["user_id"],
                        "actor_role": "escrow_bank",
                        "amount": float(body.amount),
                        "reference": ref,
                        "timestamp": now,
                        "created_at": now,
                    },
                    session=session,
                )
    except HTTPException:
        raise

    return {"message": "Deposit recorded", "new_balance": balance_after}


@router.get("/api/deals/{deal_id}/accounts/{account_id}/transactions")
async def account_transactions(deal_id: str, account_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = (
        db.transactions.find(
            {"deal_id": deal_id, "$or": [{"to_account_id": account_id}, {"from_account_id": account_id}]},
            {"_id": 0},
        )
        .sort("executed_at", -1)
        .limit(200)
    )
    return [t async for t in cursor]
