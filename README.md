# EscrowOS (MVP)

Implementation of [../spec.md](../spec.md) — project finance escrow automation with PDF RAG, per-field extraction, waterfall engine, and role-based APIs.

## Prerequisites

- Python 3.11+, [uv](https://github.com/astral-sh/uv)
- Node 18+ (for Vite frontend)
- MongoDB (local or Atlas). For **MongoDB transactions** (waterfall execute, extraction approve), use a replica set or Atlas.
- [Voyage AI](https://www.voyageai.com/) API key (embeddings + rerank)
- [Ollama](https://ollama.com/) with `mistral-nemo` pulled

## Backend

```bash
cd escrow-os/backend
cp ../.env.example ../.env   # or copy to backend/.env
# Edit .env: MONGODB_URI, VOYAGE_API_KEY, JWT_SECRET (spec Appendix A)

uv sync
uv run uvicorn main:app --reload --port 8000
```

Open http://127.0.0.1:8000/docs

Demo users (created on API startup if that **email** is not already in MongoDB):

| Email | Password | Role |
|--------|-----------|------|
| **escrow@escrowos.local** | **escrow_dev** | escrow_bank (sees all deals) |
| **concessionaire@escrowos.local** | **conc_dev** | concessionaire |
| **lenders@escrowos.local** | **lenders_dev** | lenders_rep |
| **authority@escrowos.local** | **authority_dev** | authority |

Non–escrow-bank roles only see deals listed in their `deal_ids`. On **extraction approve** and **Go Live**, the API adds that `deal_id` to all `concessionaire`, `lenders_rep`, and `authority` users (MVP demo). On API startup, existing **ACTIVE** and **PENDING_ACTIVATION** deals are backfilled the same way. You can still edit `deal_ids` manually in MongoDB if you need tighter access control.

## Frontend

```bash
cd escrow-os/frontend
npm install
npm run dev
```

Open http://localhost:5173 — API is proxied to port 8000.

## Deal lifecycle (summary)

1. `POST /api/deals` — shell (DRAFT)
2. `POST /api/deals/{id}/ingest` — PDF written to `uploads/` for chunking, then **discarded** after chunks are stored (MVP); → Voyage embed → `extract_all_fields` → `extraction_draft`
3. `PATCH /api/deals/{id}/extraction` — manual corrections
4. `POST /api/deals/{id}/extraction/approve` — copies draft to deal fields, creates sub-accounts (PENDING_ACTIVATION)
5. `POST /api/deals/{id}/activate` — ACTIVE + scheduler jobs + audit

## Notes

- Set `USE_ATLAS_VECTOR_SEARCH=true` and create an Atlas Vector Search index on `chunks.embedding` to use `$vectorSearch` with `vector_score`; otherwise the backend uses in-process cosine similarity (dev-friendly).
- Appendix C in the spec recommends **hatchling**; this repo uses **setuptools** for a flat `main.py` layout so `uv sync` installs routers/services cleanly.
