import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from db.mongo import get_db
from deps import deal_accessible, get_current_user, require_roles

router = APIRouter(tags=["compliance"])


class ComplianceCreate(BaseModel):
    event_type: str = Field(..., min_length=3)
    description: str = ""
    cure_period_days: int | None = None
    start_date: str | None = None


@router.get("/api/deals/{deal_id}/compliance")
async def list_compliance(deal_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = db.compliance_events.find({"deal_id": deal_id}, {"_id": 0}).sort("created_at", -1).limit(200)
    return [e async for e in cursor]


@router.post("/api/deals/{deal_id}/compliance", status_code=status.HTTP_201_CREATED)
async def create_compliance(
    deal_id: str,
    body: ComplianceCreate,
    user: dict = Depends(require_roles("lenders_rep", "authority")),
):
    await deal_accessible(deal_id, user)
    db = get_db()
    eid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    doc = {
        "event_id": eid,
        "deal_id": deal_id,
        "event_type": body.event_type,
        "triggered_by_user_id": user["user_id"],
        "triggered_by_role": user.get("role"),
        "description": body.description,
        "cure_period_days": body.cure_period_days,
        "start_date": body.start_date or now.date().isoformat(),
        "deadline": None,
        "status": "OPEN",
        "created_at": now,
        "supporting_documents": [],
    }
    await db.compliance_events.insert_one(doc)
    return {"event_id": eid}


@router.get("/api/deals/{deal_id}/compliance/{event_id}")
async def get_compliance_event(deal_id: str, event_id: str, user: dict = Depends(get_current_user)):
    await deal_accessible(deal_id, user)
    db = get_db()
    e = await db.compliance_events.find_one({"deal_id": deal_id, "event_id": event_id}, {"_id": 0})
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return e


@router.post("/api/deals/{deal_id}/compliance/{event_id}/remedy")
async def remedy_event(deal_id: str, event_id: str, user: dict = Depends(require_roles("lenders_rep"))):
    await deal_accessible(deal_id, user)
    db = get_db()
    now = datetime.now(timezone.utc)
    r = await db.compliance_events.update_one(
        {"deal_id": deal_id, "event_id": event_id},
        {"$set": {"status": "REMEDIED", "remedied_at": now}},
    )
    if r.matched_count == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return {"ok": True}
