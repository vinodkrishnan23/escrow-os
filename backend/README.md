# EscrowOS backend

Run from this directory:

```bash
uv sync
uv run uvicorn main:app --reload --port 8000
```

Copy `.env.example` from `escrow-os/` to `.env` here (or use parent `.env`) and set `MONGODB_URI`, `VOYAGE_API_KEY`, and `JWT_SECRET` (HS256 MVP per spec).
