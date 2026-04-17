import json
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import get_settings
from deps import deal_accessible, get_current_user
from services.rag_service import format_rag_chunk_for_prompt, generate_stream, rerank_chunks_async, search_chunks

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)


@router.post("/api/deals/{deal_id}/chat")
async def chat_stream(
    deal_id: str,
    body: ChatRequest,
    user: Annotated[dict, Depends(get_current_user)],
):
    await deal_accessible(deal_id, user)
    settings = get_settings()
    chunks = await search_chunks(body.question, deal_id, top_k=settings.top_k)
    chunks = await rerank_chunks_async(body.question, chunks, top_n=settings.rerank_top_n)
    context_texts = [format_rag_chunk_for_prompt(c) for c in chunks]
    sources_payload = {
        "chunks": [
            {
                "chunk_index": c.get("chunk_index", 0),
                "page_numbers": c.get("page_numbers") or [],
                "score": c.get("rerank_score", c.get("vector_score", 0)),
                "vector_score": c.get("vector_score"),
                "rerank_score": c.get("rerank_score"),
                "text": (c.get("text") or "")[:800],
                "page_full_text": (c.get("page_full_text") or "")[:2000],
            }
            for c in chunks
        ]
    }

    async def event_stream():
        full = ""
        async for token in generate_stream(body.question, context_texts):
            full += token
            yield f"data: {token}\n\n"
        yield f"data: [SOURCES]{json.dumps(sources_payload)}\n\n"
        yield "data: [DONE]\n\n"
        from datetime import datetime, timezone

        from db.mongo import get_db

        await get_db().chat_history.insert_one(
            {
                "deal_id": deal_id,
                "user_id": user["user_id"],
                "question": body.question,
                "answer": full,
                "cited_chunks": sources_payload["chunks"],
                "created_at": datetime.now(timezone.utc),
            }
        )

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/api/deals/{deal_id}/chat/history")
async def chat_history(deal_id: str, user: Annotated[dict, Depends(get_current_user)]):
    from db.mongo import get_db

    await deal_accessible(deal_id, user)
    db = get_db()
    cursor = (
        db.chat_history.find({"deal_id": deal_id, "user_id": user["user_id"]}, {"_id": 0})
        .sort("created_at", -1)
        .limit(50)
    )
    rows = [r async for r in cursor]
    return {"items": list(reversed(rows))}
