"""Remove a deal and all related documents from MongoDB (and local scheduler / PDF)."""

import asyncio
import logging

from config import get_settings
from db.mongo import get_db
from services.compliance_scheduler import unregister_deal_compliance_jobs

log = logging.getLogger(__name__)

_DEAL_SCOPED_COLLECTIONS = (
    "chunks",
    "chat_history",
    "withdrawal_requests",
    "transactions",
    "compliance_events",
    "audit_log",
    "sub_accounts",
)


async def purge_deal_cascade(deal_id: str) -> dict[str, int]:
    """
    Delete the deal row and every document in known collections keyed by deal_id.
    Also removes compliance scheduler jobs, optional uploads/{deal_id}.pdf, and
    drops deal_id from users.deal_ids.
    """
    unregister_deal_compliance_jobs(deal_id)

    upload_dir = get_settings().upload_dir
    try:
        upload_dir.mkdir(parents=True, exist_ok=True)
        pdf = upload_dir / f"{deal_id}.pdf"
        pdf.unlink(missing_ok=True)
    except OSError as e:
        log.debug("PDF cleanup skipped for %s: %s", deal_id, e)

    db = get_db()
    flt = {"deal_id": deal_id}

    async def _delete_many(coll_name: str) -> tuple[str, int]:
        coll = getattr(db, coll_name)
        res = await coll.delete_many(flt)
        return coll_name, res.deleted_count

    pairs = await asyncio.gather(*[_delete_many(name) for name in _DEAL_SCOPED_COLLECTIONS])
    counts: dict[str, int] = dict(pairs)

    deal_res = await db.deals.delete_one({"deal_id": deal_id})
    counts["deals"] = deal_res.deleted_count

    user_res = await db.users.update_many({"deal_ids": deal_id}, {"$pull": {"deal_ids": deal_id}})
    counts["users_deal_ids_pulled"] = user_res.modified_count

    return counts
