import asyncio
import json

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse

from deps import deal_accessible, require_roles
from services.ingest_service import run_ingest

router = APIRouter(tags=["ingest"])


@router.post("/api/deals/{deal_id}/ingest")
async def ingest_pdf(
    deal_id: str,
    file: UploadFile = File(...),
    user: dict = Depends(require_roles("escrow_bank")),
    stream: bool = Query(False, description="If true, stream Server-Sent Events with pipeline progress"),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "PDF file required")
    deal = await deal_accessible(deal_id, user)
    if deal.get("status") != "DRAFT":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ingest only allowed while deal is DRAFT")
    raw = await file.read()

    if not stream:
        return await run_ingest(deal_id, raw, file.filename)

    queue: asyncio.Queue = asyncio.Queue()

    def emit(ev: dict) -> None:
        queue.put_nowait(ev)

    async def runner() -> None:
        try:
            await run_ingest(deal_id, raw, file.filename, emit=emit)
        except Exception as e:
            queue.put_nowait({"stage": "error", "status": "failed", "message": str(e)})
        finally:
            queue.put_nowait(None)

    async def sse_body():
        task = asyncio.create_task(runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item, default=str)}\n\n"
        finally:
            await task

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(sse_body(), media_type="text/event-stream", headers=headers)
