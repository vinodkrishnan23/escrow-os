# EscrowOS (MVP)

Project finance escrow automation: PDF RAG, per-field extraction, waterfall engine, and role-based APIs.

## Repository layout

- `backend/` — FastAPI + MongoDB + Voyage + Ollama
- `frontend/` — Vite + React (dev server proxies `/api` to the backend)

If you also have the monorepo parent folder, the full product spec lives at `../spec.md` relative to this directory.

## Prerequisites

| Tool | Notes |
|------|--------|
| **Python** | 3.11+ |
| **uv** | Python env and deps — [install uv](https://docs.astral.sh/uv/getting-started/installation/) |
| **Node.js** | 18+ (20 LTS recommended) |
| **MongoDB** | Local or Atlas. **Multi-document transactions** (extraction approve, waterfall execute, inflows) require a **replica set** — use **MongoDB Atlas** or a single-node replica set locally (plain `mongod` without `--replSet` will error on those flows). |
| **Voyage AI** | API key for embeddings + rerank ([Voyage AI](https://www.voyageai.com/)) |
| **Ollama** | Running locally with the chat/extraction model pulled — see below |

### Ollama

1. Install [Ollama](https://ollama.com/) and start it (menu bar app on macOS, or `ollama serve`).
2. Pull the default model (must match `OLLAMA_MODEL` / `OLLAMA_EXTRACTION_MODEL` in `.env`):

```bash
ollama pull gemma3:12b
```

3. Confirm: `curl -s http://localhost:11434/api/tags` should list the model.

## Quick start

From the **repository root** (`escrow-os/` — the folder that contains `backend/` and `frontend/`):

### 1. Environment

```bash
cp .env.example .env
```

Edit `.env` and set at least:

- **`MONGODB_URI`** — Atlas SRV or local replica set URI
- **`VOYAGE_API_KEY`** — from Voyage AI
- **`JWT_SECRET`** — any long random string (required for login; HS256 MVP)

Optional: `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `USE_ATLAS_VECTOR_SEARCH`, etc. (see `.env.example`).

The backend loads `.env` from the repo root or from `backend/` (`config.py` checks both).

### 2. Backend

```bash
cd backend
uv sync
uv run uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Keep this terminal open. API docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

### 3. Frontend (separate terminal)

```bash
cd frontend
npm install
npm run dev
```

App: [http://localhost:5173](http://localhost:5173) — `/api` is proxied to `http://127.0.0.1:8000`.

### 4. Sign in

Demo users are inserted on API startup if that **email** is not already in MongoDB:

| Email | Password | Role |
|--------|-----------|------|
| **escrow@escrowos.local** | **escrow_dev** | escrow_bank (sees all deals) |
| **concessionaire@escrowos.local** | **conc_dev** | concessionaire |
| **lenders@escrowos.local** | **lenders_dev** | lenders_rep |
| **authority@escrowos.local** | **authority_dev** | authority |

Non–escrow-bank roles only see deals listed in their `deal_ids`. On **extraction approve** and **Go Live**, the API adds that `deal_id` to all `concessionaire`, `lenders_rep`, and `authority` users (MVP demo). On API startup, existing **ACTIVE** and **PENDING_ACTIVATION** deals are backfilled the same way. You can still edit `deal_ids` manually in MongoDB for tighter access control.

## Production build (frontend)

```bash
cd frontend
npm run build
npm run preview   # optional: test the static build
```

## Deal lifecycle (summary)

1. `POST /api/deals` — shell (DRAFT)
2. `POST /api/deals/{id}/ingest` — PDF written to `backend/uploads/` for chunking, then discarded after chunks are stored (MVP); Voyage embed → `extract_all_fields` → `extraction_draft`
3. `PATCH /api/deals/{id}/extraction` — manual corrections
4. `POST /api/deals/{id}/extraction/approve` — copies draft to deal fields, creates sub-accounts (PENDING_ACTIVATION)
5. `POST /api/deals/{id}/activate` — ACTIVE + scheduler jobs + audit

## MongoDB Atlas vector search (optional)

Set `USE_ATLAS_VECTOR_SEARCH=true` in `.env`. Embeddings are produced with **Voyage** `voyage-context-3` at **`VECTOR_DIMENSIONS`** (default **1024**); the index must match that dimension count.

**Where to create the index**

- **Database:** `MONGODB_DATABASE` (default `escrow_os`)
- **Collection:** `chunks` (same as `MONGODB_COLLECTION` default)
- **Index name:** `VECTOR_INDEX_NAME` (default `chunk_vector_index`) — must match what the backend passes to `$vectorSearch` (`config.py` / `rag_service.py`)

**Index definition (JSON)**

In Atlas: **Database** → your cluster → **Browse Collections** → select `escrow_os` → `chunks` → **Search Indexes** → **Create Search Index** → **JSON Editor** → **Vector Search**, then paste:

```json
{
  "fields": [
    {
      "type": "vector",
      "path": "embedding",
      "numDimensions": 1024,
      "similarity": "cosine"
    },
    {
      "type": "filter",
      "path": "deal_id"
    }
  ]
}
```

Set the index **name** to `chunk_vector_index` (or your `VECTOR_INDEX_NAME` value).

The **`deal_id` filter field** is required for the RAG query in `services/rag_service.py`, which runs `$vectorSearch` with `filter: { deal_id: { $eq: ... } }`. If you change `VECTOR_DIMENSIONS` in `.env`, update **`numDimensions`** to the same value.

If `USE_ATLAS_VECTOR_SEARCH` is false or unset, the backend uses in-process cosine similarity over `chunks` (fine for development; no Atlas index needed).

## Local MongoDB as a single-node replica set (optional)

If you use Docker, a minimal replica set for development:

```bash
docker run -d --name escrow-mongo -p 27017:27017 mongo:7 --replSet rs0
```

Then connect with `mongosh` and run `rs.initiate()` once. Use `MONGODB_URI=mongodb://127.0.0.1:27017/?replicaSet=rs0` (database name is still taken from `MONGODB_DATABASE` in `.env`).

## Troubleshooting

| Issue | What to check |
|--------|----------------|
| **`RuntimeError: Set JWT_SECRET for auth`** | Set `JWT_SECRET` in `.env` and restart the backend. |
| **Transaction / multi-document errors from MongoDB** | Use Atlas or a replica set URI, not a standalone `mongod` without `--replSet`. |
| **Embedding / Voyage errors** | `VOYAGE_API_KEY` in `.env`; billing/quota on the Voyage account. |
| **Ollama connection errors** | Ollama running; model pulled; `OLLAMA_BASE_URL` matches (default `http://localhost:11434`). |
| **Frontend can’t reach API** | Backend on port **8000**; dev server on **5173**; use the Vite dev server so `/api` is proxied. |
| **CORS** | Defaults include `http://localhost:5173` and `http://127.0.0.1:5173` (`config.py` `cors_origins`). |

## Implementation note

Appendix C in the monorepo spec mentions **hatchling**; this package uses **setuptools** with a flat `main.py` layout so `uv sync` installs routers and services cleanly.
