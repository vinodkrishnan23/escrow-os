import numpy as np

from db.mongo import get_db


def _cosine(a: list[float], b: list[float]) -> float:
    va = np.array(a, dtype=np.float64)
    vb = np.array(b, dtype=np.float64)
    d = np.linalg.norm(va) * np.linalg.norm(vb)
    if d == 0:
        return 0.0
    return float(np.dot(va, vb) / d)


async def cosine_search_chunks(deal_id: str, query_embedding: list[float], limit: int) -> list[dict]:
    db = get_db()
    scored: list[tuple[float, dict]] = []
    async for doc in db.chunks.find(
        {"deal_id": deal_id},
        {
            "text": 1,
            "page_full_text": 1,
            "embedding": 1,
            "chunk_index": 1,
            "chunk_id": 1,
            "page_numbers": 1,
        },
    ):
        emb = doc.get("embedding")
        if not emb:
            continue
        score = _cosine(query_embedding, emb)
        scored.append(
            (
                score,
                {
                    "chunk_id": doc.get("chunk_id"),
                    "chunk_index": doc.get("chunk_index", 0),
                    "text": doc.get("text", ""),
                    "page_full_text": doc.get("page_full_text") or "",
                    "page_numbers": doc.get("page_numbers") or [],
                    "vector_score": round(score, 6),
                },
            )
        )
    scored.sort(key=lambda x: x[0], reverse=True)
    return [d for _, d in scored[:limit]]
