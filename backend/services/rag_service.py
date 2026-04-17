import asyncio
import json
from collections.abc import AsyncIterator
from functools import lru_cache

import httpx

from config import get_settings
from db.mongo import get_db
from services.embeddings import embed_query
from services.vector_cosine import cosine_search_chunks


def format_rag_chunk_for_prompt(chunk: dict) -> str:
    """
    Build LLM context: retrieved chunk (vector hit) plus full PDF page text when stored.
    Embeddings are on `text` only; `page_full_text` widens context at answer time.
    """
    text = (chunk.get("text") or "").strip()
    page_full = (chunk.get("page_full_text") or "").strip()
    pages = chunk.get("page_numbers") or []
    nums: list[int] = []
    for p in pages:
        try:
            nums.append(int(p))
        except (TypeError, ValueError):
            continue
    lo, hi = (min(nums), max(nums)) if nums else (None, None)
    header = ""
    if lo is not None:
        header = f"[PDF page {lo}]" if lo == hi else f"[PDF pages {lo}-{hi}]"

    if page_full and page_full != text:
        parts = [
            *( [header] if header else [] ),
            "--- Retrieved chunk (embedding match) ---",
            text,
            "--- Full text of this PDF page ---",
            page_full,
        ]
        return "\n".join(parts)
    if header:
        return f"{header}\n{text}"
    return text


@lru_cache
def _voyage_client():
    import voyageai

    key = get_settings().voyage_api_key
    if not key:
        return None
    return voyageai.Client(api_key=key)


async def search_chunks(question: str, deal_id: str, top_k: int | None = None) -> list[dict]:
    s = get_settings()
    top_k = top_k if top_k is not None else s.top_k
    q_emb = await embed_query(question)
    db = get_db()
    if s.use_atlas_vector_search:
        pipeline = [
            {
                "$vectorSearch": {
                    "index": s.vector_index_name,
                    "path": "embedding",
                    "queryVector": q_emb,
                    "numCandidates": 200,
                    "limit": top_k,
                    "filter": {"deal_id": {"$eq": deal_id}},
                }
            },
            {
                "$project": {
                    "text": 1,
                    "page_full_text": 1,
                    "chunk_index": 1,
                    "chunk_id": 1,
                    "page_numbers": 1,
                    "vector_score": {"$meta": "vectorSearchScore"},
                }
            },
        ]
        return await db.chunks.aggregate(pipeline).to_list(length=top_k)
    return await cosine_search_chunks(deal_id, q_emb, top_k)


def rerank_chunks(question: str, chunks: list[dict], top_n: int | None = None) -> list[dict]:
    if not chunks:
        return []
    s = get_settings()
    top_n = top_n if top_n is not None else s.rerank_top_n
    documents = [c["text"] for c in chunks]
    client = _voyage_client()
    if client is None:
        out = []
        for i, c in enumerate(chunks[:top_n]):
            x = c.copy()
            x["rerank_score"] = round(1.0 - i * 0.05, 4)
            out.append(x)
        return out
    result = client.rerank(
        query=question,
        documents=documents,
        model="rerank-2",
        top_k=min(top_n, len(documents)),
    )
    reranked = []
    for item in result.results:
        chunk = chunks[item.index].copy()
        chunk["rerank_score"] = round(float(item.relevance_score), 4)
        reranked.append(chunk)
    return reranked


async def generate_stream(question: str, context_chunks: list[str]) -> AsyncIterator[str]:
    context = "\n\n---\n\n".join(context_chunks)
    s = get_settings()

    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream(
            "POST",
            f"{s.ollama_base_url}/api/chat",
            json={
                "model": s.ollama_model,
                "stream": True,
                "options": {
                    "temperature": 0.0,
                    "repeat_penalty": 1.1,
                    "num_ctx": 8192,
                },
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a document question-answering assistant. "
                            "You MUST answer using ONLY the context passages below. "
                            "Do NOT use any prior knowledge. "
                            "If the answer is present in the context, state it directly "
                            "and quote the relevant text. "
                            "If the answer is truly not in the context, say only: "
                            "'Not found in the document.'"
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Context passages:\n\n{context}\n\n"
                            f"Question: {question}\n\n"
                            f"Answer based strictly on the context above:"
                        ),
                    },
                ],
            },
        ) as resp:
            buffer = ""
            async for raw_bytes in resp.aiter_bytes():
                buffer += raw_bytes.decode("utf-8", errors="replace")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    token = data.get("message", {}).get("content", "")
                    if token:
                        yield token
                    if data.get("done"):
                        return


async def rerank_chunks_async(question: str, chunks: list[dict], top_n: int | None = None) -> list[dict]:
    return await asyncio.to_thread(rerank_chunks, question, chunks, top_n)
