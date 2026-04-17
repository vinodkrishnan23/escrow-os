import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

load_dotenv()

from config import get_settings
from db.mongo import close_client, get_db
from deps import get_current_user_sse
from password_crypto import hash_password
from routers import accounts, audit, auth, chat, compliance, deals, ingest, requests, waterfall
from services.compliance_scheduler import start_scheduler, shutdown_scheduler
from services.notification_service import subscribe, unsubscribe

log = logging.getLogger(__name__)


# Inserted on startup if no row with that email exists (so a non-empty DB still gets demo logins).
_DEMO_USERS: tuple[tuple[str, str, str, str], ...] = (
    ("escrow@escrowos.local", "Escrow Bank Admin", "escrow_bank", "escrow_dev"),
    ("concessionaire@escrowos.local", "Concessionaire", "concessionaire", "conc_dev"),
    ("lenders@escrowos.local", "Lenders Representative", "lenders_rep", "lenders_dev"),
    ("authority@escrowos.local", "Authority", "authority", "authority_dev"),
)


async def _seed_users() -> None:
    db = get_db()
    now = datetime.now(timezone.utc)
    added = 0
    for email, name, role, password in _DEMO_USERS:
        if await db.users.find_one({"email": email}):
            continue
        await db.users.insert_one(
            {
                "user_id": str(uuid.uuid4()),
                "email": email,
                "name": name,
                "role": role,
                "deal_ids": [],
                "is_active": True,
                "password_hash": hash_password(password),
                "created_at": now,
            },
        )
        added += 1
    if added:
        log.warning(
            "Seeded %s demo user(s) — escrow@escrowos.local / escrow_dev (see README for others); change in production",
            added,
        )


async def _backfill_party_deal_access() -> None:
    """Link existing ACTIVE / PENDING_ACTIVATION deals to party roles (same as approve/activate)."""
    db = get_db()
    deal_ids = await db.deals.distinct(
        "deal_id",
        {"status": {"$in": ["ACTIVE", "PENDING_ACTIVATION"]}},
    )
    if not deal_ids:
        return
    await db.users.update_many(
        {"role": {"$in": ["concessionaire", "lenders_rep", "authority"]}},
        {"$addToSet": {"deal_ids": {"$each": list(deal_ids)}}},
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _seed_users()
    await _backfill_party_deal_access()
    start_scheduler()
    yield
    shutdown_scheduler()
    await close_client()


app = FastAPI(title="EscrowOS API", version="0.1.0", lifespan=lifespan)
s = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(deals.router)
app.include_router(ingest.router)
app.include_router(chat.router)
app.include_router(accounts.router)
app.include_router(waterfall.router)
app.include_router(requests.router)
app.include_router(compliance.router)
app.include_router(audit.router)


@app.get("/health")
async def health():
    db = get_db()
    try:
        await db.command("ping")
        mongo_ok = True
    except Exception:
        mongo_ok = False
    return {"mongodb": mongo_ok}


@app.get("/")
async def root():
    return {"service": "escrow-os-backend", "docs": "/docs"}


@app.get("/api/notifications/stream")
async def notification_stream(user: dict = Depends(get_current_user_sse)):
    uid = user["user_id"]
    queue = await subscribe(uid)

    async def event_generator():
        try:
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield f"data: {json.dumps(payload)}\n\n"
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps({'type': 'HEARTBEAT'})}\n\n"
        except asyncio.CancelledError:
            raise
        finally:
            await unsubscribe(uid)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
