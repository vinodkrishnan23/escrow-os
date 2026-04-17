from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from db.mongo import get_db
from deps import deal_accessible, get_current_user, require_roles
from services.waterfall_engine import execute_waterfall, preview_waterfall

router = APIRouter(tags=["waterfall"])


class WaterfallExecuteBody(BaseModel):
    run_id: str


@router.post("/api/deals/{deal_id}/waterfall/preview")
async def waterfall_preview(deal_id: str, user: dict = Depends(require_roles("escrow_bank"))):
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "ACTIVE":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deal must be ACTIVE")
    try:
        return await preview_waterfall(deal_id, deal=deal)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.post("/api/deals/{deal_id}/waterfall/execute")
async def waterfall_execute(
    deal_id: str,
    body: WaterfallExecuteBody,
    user: dict = Depends(require_roles("escrow_bank")),
):
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "ACTIVE":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Deal must be ACTIVE")
    try:
        return await execute_waterfall(deal_id, user["user_id"], body.run_id)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    except RuntimeError as e:
        if str(e) in ("CONCURRENT_SUB_UPDATE", "CONCURRENT_MASTER_UPDATE"):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Balances changed during execution; refresh accounts and run preview again",
            ) from e
        raise


@router.get("/api/deals/{deal_id}/waterfall/history")
async def waterfall_history(deal_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = (
        db.transactions.find({"deal_id": deal_id, "transaction_type": "WATERFALL_RUN"}, {"_id": 0})
        .sort("executed_at", -1)
        .limit(100)
    )
    return [t async for t in cursor]
