"""
Real-time SSE notifications per connected user (Phase 5).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from db.mongo import get_db

log = logging.getLogger(__name__)

connections: dict[str, asyncio.Queue[dict[str, Any]]] = {}


async def subscribe(user_id: str) -> asyncio.Queue[dict[str, Any]]:
    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    connections[user_id] = q
    return q


async def unsubscribe(user_id: str) -> None:
    connections.pop(user_id, None)


async def notify(user_id: str, payload: dict[str, Any]) -> None:
    q = connections.get(user_id)
    if q is None:
        return
    try:
        await q.put(payload)
    except Exception as e:
        log.debug("notify drop user_id=%s: %s", user_id, e)


async def notify_role(deal_id: str, role: str, payload: dict[str, Any]) -> None:
    db = get_db()
    if role == "escrow_bank":
        query: dict[str, Any] = {"role": "escrow_bank"}
    else:
        query = {"role": role, "deal_ids": deal_id}
    async for u in db.users.find(query, {"user_id": 1}):
        uid = u.get("user_id")
        if uid:
            await notify(str(uid), payload)


async def broadcast_deal_live(deal_id: str, deal_name: str) -> None:
    """Notify all deal parties (and escrow bank ops) that the deal is ACTIVE."""
    payload = {
        "type": "DEAL_LIVE",
        "message": f"Deal “{deal_name}” is now live",
        "deal_id": deal_id,
    }
    for party_role in ("concessionaire", "lenders_rep", "authority", "escrow_bank"):
        await notify_role(deal_id, party_role, payload)
