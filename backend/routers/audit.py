from fastapi import APIRouter, Depends, HTTPException, status

from db.mongo import get_db
from deps import deal_accessible, get_current_user, require_roles

router = APIRouter(tags=["audit"])


@router.get("/api/deals/{deal_id}/audit")
async def list_audit(
    deal_id: str,
    user: dict = Depends(get_current_user),
    skip: int = 0,
    limit: int = 50,
):
    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = (
        db.audit_log.find({"deal_id": deal_id}, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(min(limit, 200))
    )
    return [x async for x in cursor]


@router.post("/api/deals/{deal_id}/audit/export")
async def export_audit(deal_id: str, user: dict = Depends(require_roles("escrow_bank", "lenders_rep"))):
    await deal_accessible(deal_id, user)
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "PDF export not implemented in MVP")
