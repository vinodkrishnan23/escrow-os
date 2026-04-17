import re
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import fitz
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import get_settings
from db.mongo import get_db
from services.embeddings import contextual_embed_document_chunks
from services.extraction_service import extract_all_fields

EmitFn = Optional[Callable[[dict], None]]


def deduplicate_text(text: str) -> str:
    for _ in range(3):
        text = re.sub(r"\b(\w+)(\s+\1\b)+", r"\1", text, flags=re.IGNORECASE)
    lines = text.split("\n")
    deduped: list[str] = []
    for line in lines:
        if not deduped or line.strip() != deduped[-1].strip():
            deduped.append(line)
    return re.sub(r" {2,}", " ", "\n".join(deduped)).strip()


def _raw_page_texts(file_bytes: bytes) -> list[tuple[int, str]]:
    """1-based page index and raw block-joined text per page (before dedupe)."""
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    out: list[tuple[int, str]] = []
    for i, page in enumerate(doc):
        blocks = page.get_text("blocks")
        blocks = sorted(blocks, key=lambda b: (round(b[1] / 20), b[0]))
        page_text = "\n".join(b[4].strip() for b in blocks if b[6] == 0)
        out.append((i + 1, page_text))
    doc.close()
    return out


def extract_pdf_pages(file_bytes: bytes) -> list[tuple[int, str]]:
    """Return (page_number, text) for each non-empty page; text is deduped per page."""
    rows: list[tuple[int, str]] = []
    for page_num, page_text in _raw_page_texts(file_bytes):
        cleaned = deduplicate_text(page_text).strip()
        if cleaned:
            rows.append((page_num, cleaned))
    return rows


def extract_pdf_text(file_bytes: bytes) -> str:
    """Full document text (join of per-page deduped text). Used for metrics and callers."""
    parts = extract_pdf_pages(file_bytes)
    return "\n\n".join(t for _, t in parts)


def _emit(emit: EmitFn, event: dict) -> None:
    if emit:
        emit(event)


async def run_ingest(deal_id: str, pdf_bytes: bytes, filename: str, emit: EmitFn = None) -> dict:
    s = get_settings()

    _emit(
        emit,
        {
            "stage": "receive",
            "status": "running",
            "message": "Saving PDF to local uploads directory",
        },
    )
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    path: Path = s.upload_dir / f"{deal_id}.pdf"
    path.write_bytes(pdf_bytes)
    repo_url = f"file://{path.resolve()}"
    _emit(
        emit,
        {
            "stage": "receive",
            "status": "done",
            "message": "Upload saved",
            "meta": {"bytes": len(pdf_bytes), "filename": filename},
        },
    )

    _emit(
        emit,
        {
            "stage": "parse_pdf",
            "status": "running",
            "message": "Extracting text from PDF (PyMuPDF)",
        },
    )
    full_text = extract_pdf_text(pdf_bytes)
    page_rows = extract_pdf_pages(pdf_bytes)
    _emit(
        emit,
        {
            "stage": "parse_pdf",
            "status": "done",
            "message": "Text extracted",
            "meta": {"char_count": len(full_text), "page_count": len(page_rows)},
        },
    )

    _emit(
        emit,
        {
            "stage": "chunk",
            "status": "running",
            "message": "Splitting text into chunks for embedding (per-page, page stored on each chunk)",
        },
    )
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=0,
        separators=["\n\n\n", "\n\n", ";\n", "\n", " "],
    )
    chunks: list[str] = []
    chunk_page_numbers: list[list[int]] = []
    chunk_page_full_texts: list[str] = []
    for page_num, page_text in page_rows:
        for piece in splitter.split_text(page_text):
            piece = piece.strip()
            if not piece:
                continue
            chunks.append(piece)
            chunk_page_numbers.append([page_num])
            chunk_page_full_texts.append(page_text)
    _emit(
        emit,
        {
            "stage": "chunk",
            "status": "done",
            "message": "Chunking complete",
            "meta": {"chunk_count": len(chunks)},
        },
    )

    db = get_db()
    _emit(
        emit,
        {
            "stage": "clear_chunks",
            "status": "running",
            "message": "Removing any prior chunk vectors for this deal",
        },
    )
    await db.chunks.delete_many({"deal_id": deal_id})
    _emit(emit, {"stage": "clear_chunks", "status": "done", "message": "Prior chunks cleared"})

    now = datetime.now(timezone.utc)
    docs: list[dict] = []

    if chunks:
        _emit(
            emit,
            {
                "stage": "embed",
                "status": "running",
                "message": "Embedding chunks with Voyage AI (contextualized) — can take a minute",
            },
        )
        embeddings = await contextual_embed_document_chunks(chunks)
        if len(embeddings) != len(chunks):
            raise RuntimeError("Embedding count mismatch")
        _emit(
            emit,
            {
                "stage": "embed",
                "status": "done",
                "message": "Embeddings ready",
                "meta": {"vectors": len(embeddings), "dimensions": len(embeddings[0]) if embeddings else 0},
            },
        )

        for i, (text, emb, pages, page_full) in enumerate(
            zip(chunks, embeddings, chunk_page_numbers, chunk_page_full_texts, strict=True),
        ):
            docs.append(
                {
                    "chunk_id": str(uuid.uuid4()),
                    "deal_id": deal_id,
                    "document_id": deal_id,
                    "filename": filename,
                    "chunk_index": i,
                    "text": text,
                    "page_full_text": page_full,
                    "embedding": emb,
                    "page_numbers": pages,
                    "created_at": now,
                }
            )

        _emit(
            emit,
            {
                "stage": "store",
                "status": "running",
                "message": "Inserting chunk documents into MongoDB",
            },
        )
        await db.chunks.insert_many(docs)
        _emit(
            emit,
            {
                "stage": "store",
                "status": "done",
                "message": "Chunks stored",
                "meta": {"inserted": len(docs)},
            },
        )
    else:
        _emit(
            emit,
            {
                "stage": "embed",
                "status": "done",
                "message": "No chunks to embed",
                "meta": {"skipped": True},
            },
        )
        _emit(
            emit,
            {
                "stage": "store",
                "status": "done",
                "message": "Nothing to store",
                "meta": {"inserted": 0},
            },
        )

    _emit(
        emit,
        {
            "stage": "deal_update",
            "status": "running",
            "message": "Updating deal record (ingested_at, contract reference)",
        },
    )
    await db.deals.update_one(
        {"deal_id": deal_id},
        {"$set": {"contract_pdf_url": repo_url, "ingested_at": now}},
    )
    _emit(emit, {"stage": "deal_update", "status": "done", "message": "Deal metadata updated"})

    _emit(
        emit,
        {
            "stage": "discard_pdf",
            "status": "running",
            "message": "Deleting temporary PDF from disk (MVP: keep only chunks)",
        },
    )
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    _emit(emit, {"stage": "discard_pdf", "status": "done", "message": "Temporary file removed"})

    _emit(
        emit,
        {
            "stage": "extract",
            "status": "running",
            "message": "Running RAG + LLM extraction for all spec fields",
        },
    )
    extraction_draft = await extract_all_fields(deal_id, emit=emit)
    _emit(emit, {"stage": "extract", "status": "done", "message": "Extraction draft ready for review"})

    result = {
        "document_id": deal_id,
        "chunk_count": len(chunks),
        "extraction_draft": extraction_draft,
    }
    _emit(
        emit,
        {
            "stage": "complete",
            "status": "done",
            "message": "Ingest pipeline finished",
            "result": result,
        },
    )
    return result
