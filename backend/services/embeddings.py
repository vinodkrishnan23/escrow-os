import asyncio
from functools import lru_cache

from config import get_settings


@lru_cache
def _voyage_client():
    import voyageai

    key = get_settings().voyage_api_key
    if not key:
        return None
    return voyageai.Client(api_key=key)


def _flatten_contextualized_vectors(res) -> list[list[float]]:
    """voyageai returns ContextualizedEmbeddingsObject with `.results[].embeddings`, not `.embeddings`."""
    results = getattr(res, "results", None)
    if not results:
        raise RuntimeError(f"Unexpected Voyage response: empty results ({type(res).__name__})")
    flat: list[list[float]] = []
    for item in results:
        block = getattr(item, "embeddings", None) or []
        for vec in block:
            if not vec:
                continue
            flat.append([float(x) for x in vec])
    return flat


async def contextual_embed_document_chunks(chunks: list[str]) -> list[list[float]]:
    if not chunks:
        return []
    client = _voyage_client()
    if client is None:
        raise RuntimeError("VOYAGE_API_KEY is required")

    s = get_settings()

    def _call():
        res = client.contextualized_embed(
            inputs=[chunks],
            model="voyage-context-3",
            input_type="document",
            output_dimension=s.vector_dimensions,
        )
        flat = _flatten_contextualized_vectors(res)
        if len(flat) != len(chunks):
            raise RuntimeError(f"Voyage returned {len(flat)} embeddings for {len(chunks)} chunks")
        return flat

    return await asyncio.to_thread(_call)


async def embed_query(text: str) -> list[float]:
    client = _voyage_client()
    if client is None:
        raise RuntimeError("VOYAGE_API_KEY is required")
    s = get_settings()

    def _call():
        res = client.contextualized_embed(
            inputs=[[text]],
            model="voyage-context-3",
            input_type="query",
            output_dimension=s.vector_dimensions,
        )
        flat = _flatten_contextualized_vectors(res)
        if len(flat) != 1:
            raise RuntimeError(f"Unexpected Voyage query response: expected 1 vector, got {len(flat)}")
        return flat[0]

    return await asyncio.to_thread(_call)
