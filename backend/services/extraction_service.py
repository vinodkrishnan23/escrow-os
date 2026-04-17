"""
RAG-based per-field extraction using EXTRACTION_QUERIES from spec §5.8.
"""

import json
import re
from collections.abc import Callable
from copy import deepcopy
from typing import Any, Optional

import httpx

from config import get_settings
from db.mongo import get_db
from services.rag_service import format_rag_chunk_for_prompt, search_chunks

ProgressEmit = Optional[Callable[[dict], None]]

# Max characters of each chunk text included in SSE progress (full text is still used for the LLM).
_CHUNK_EMIT_TEXT_LIMIT = 8000
_PAGE_FULL_EMIT_TEXT_LIMIT = 12000

# Copied from spec.md section 5.8 — do not edit field keys without updating the spec.
EXTRACTION_QUERIES = [
    {
        "field": "parties.concessionaire.name",
        "question": "What is the full legal name of the Concessionaire company?",
        "top_k": 9,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "parties.concessionaire.registered_address",
        "question": "What is the registered office address of the Concessionaire?",
        "top_k": 9,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "parties.lenders_representative.name",
        "question": (
            "Which company or entity is defined as the Lenders Representative "
            "in this agreement? This party acts as agent for the Senior Lenders "
            "and is a signatory to this escrow agreement."
        ),
        "top_k": 12,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "parties.lenders_representative.registered_address",
        "question": (
            "What is the registered office address of the Lenders Representative, "
            "the party that acts as agent for the Senior Lenders in this agreement?"
        ),
        "top_k": 12,
        "required": False,
        "expected_type": "string",
    },
    {
        "field": "parties.escrow_bank.name",
        "question": "What is the full legal name of the Escrow Bank?",
        "top_k": 9,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "parties.escrow_bank.registered_address",
        "question": "What is the registered office address of the Escrow Bank?",
        "top_k": 9,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "parties.authority.name",
        "question": "What is the full legal name of the Authority or government sponsor?",
        "top_k": 9,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "parties.authority.registered_address",
        "question": "What is the registered office address of the Authority?",
        "top_k": 9,
        "required": False,
        "expected_type": "string",
    },
    {
        "field": "key_dates.execution_date",
        "question": "What is the execution date of this Escrow Agreement? Return in YYYY-MM-DD format.",
        "top_k": 6,
        "required": True,
        "expected_type": "date",
    },
    {
        "field": "key_dates.concession_agreement_date",
        "question": (
            "What is the date of the underlying Concession Agreement referenced in this Escrow Agreement? "
            "Return in YYYY-MM-DD format."
        ),
        "top_k": 6,
        "required": True,
        "expected_type": "date",
    },
    {
        "field": "project.name",
        "question": "What is the name of the infrastructure project covered by this agreement?",
        "top_k": 9,
        "required": True,
        "expected_type": "string",
    },
    {
        "field": "project.total_project_cost",
        "question": (
            "What is the total project cost or total contract value in rupees or the stated currency?"
        ),
        "top_k": 9,
        "required": False,
        "expected_type": "number",
    },
    {
        "field": "waterfall_rules",
        "question": (
            "Look for a section about withdrawals from the escrow account "
            "that lists items (a), (b), (c) etc. in priority order. "
            "Extract each lettered item as an element in a JSON array. "
            "Return the array as the value. "
            "Each element must have: priority (integer starting at 1), "
            "account_type (short uppercase string like TAXES or AUTHORITY_PAYMENT), "
            "description (exact text from the contract for that item). "
            "Example: {\"value\": ["
            "{\"priority\": 1, \"account_type\": \"TAXES\", \"description\": \"all taxes due and payable by the Concessionaire\"},"
            "{\"priority\": 2, \"account_type\": \"AUTHORITY_PAYMENT\", \"description\": \"all payments and Damages certified by the Authority\"}"
            "]}"
        ),
        "top_k": 6,
        "num_ctx": 8192,
        "required": True,
        "expected_type": "array",
        "array_item_schema": {
            "priority": "integer",
            "account_type": "string",
            "description": "string",
        },
    },
    {
        "field": "cure_periods.payment_default_days",
        "question": (
            "How many days is the cure period after a payment default or failure to maintain required balance? "
            "Return as an integer number of days."
        ),
        "top_k": 9,
        "required": True,
        "expected_type": "integer",
    },
    {
        "field": "cure_periods.general_default_days",
        "question": (
            "How many days is the cure period for a general default, maintenance default, or breach of covenant "
            "other than payment? Return as an integer number of days."
        ),
        "top_k": 9,
        "required": False,
        "expected_type": "integer",
    },
    {
        "field": "notification_rules.balance_alert_days_before_payment",
        "question": (
            "How many days before a scheduled payment date must the Escrow Bank send a balance notification or "
            "alert to the parties? Return as an integer number of days."
        ),
        "top_k": 6,
        "required": False,
        "expected_type": "integer",
    },
]

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def set_nested(d: dict, path: str, value: Any) -> None:
    keys = path.split(".")
    for key in keys[:-1]:
        if key not in d or not isinstance(d[key], dict):
            d[key] = {}
        d = d[key]
    d[keys[-1]] = value


def get_nested(d: dict, path: str) -> Any:
    keys = path.split(".")
    cur: Any = d
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def validate_extraction_draft_for_approval(draft: dict | None) -> list[str]:
    """
    Human-readable blockers for extraction approval (spec.md §1067–1069).
    Empty list means the draft may be approved.
    """
    if not draft or not isinstance(draft, dict):
        return ["Extraction draft is missing."]
    errors: list[str] = []
    for q in EXTRACTION_QUERIES:
        field = q["field"]
        required = bool(q.get("required"))
        expected = str(q.get("expected_type", "string"))

        if field == "waterfall_rules":
            rules = draft.get("waterfall_rules")
            if required:
                if not isinstance(rules, list):
                    errors.append(
                        "Waterfall rules must be a list — use the review table to add rules manually if extraction "
                        "did not return an array."
                    )
                elif len(rules) == 0:
                    errors.append("At least one waterfall rule is required before approval.")
                elif not all(
                    isinstance(r, dict) and str(r.get("description") or "").strip() for r in rules
                ):
                    errors.append("Each waterfall rule needs a description (and priority / account type).")
            continue

        val = get_nested(draft, field)
        if required:
            if val is None or (isinstance(val, str) and not val.strip()):
                errors.append(f"Required field empty: {field}")
                continue
            if expected == "date":
                s = str(val).strip()[:10]
                if not _ISO_DATE.match(s):
                    errors.append(f"Date must be YYYY-MM-DD: {field}")
            elif expected == "integer":
                if isinstance(val, bool) or (
                    not isinstance(val, int)
                    and not (isinstance(val, float) and val == int(val))
                    and not (isinstance(val, str) and val.strip().lstrip("-").isdigit())
                ):
                    errors.append(f"Required whole number: {field}")
            continue

        # Optional fields: still block approval if non-empty but invalid (dates / numbers / integers)
        if val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        if expected == "date":
            s = str(val).strip()[:10]
            if not _ISO_DATE.match(s):
                errors.append(f"Date must be YYYY-MM-DD or cleared: {field}")
        elif expected == "integer":
            if isinstance(val, bool) or (
                not isinstance(val, int)
                and not (isinstance(val, float) and val == int(val))
                and not (isinstance(val, str) and val.strip().lstrip("-").isdigit())
            ):
                errors.append(f"Invalid integer (clear the field or enter a whole number): {field}")
        elif expected == "number":
            try:
                float(str(val).replace(",", ""))
            except (TypeError, ValueError):
                errors.append(f"Invalid number (clear the field or enter a numeric value): {field}")
    return errors


def _coerce_value(expected_type: str, value: Any) -> Any:
    if value is None:
        return None
    if expected_type == "integer":
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None
    if expected_type == "number":
        if isinstance(value, (int, float)):
            return float(value)
        try:
            return float(str(value).replace(",", ""))
        except ValueError:
            return None
    if expected_type == "array":
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                return parsed if isinstance(parsed, list) else None
            except json.JSONDecodeError:
                return None
        return None
    if expected_type == "date":
        s = str(value).strip()[:10]
        if _ISO_DATE.match(s):
            return s
        return value
    if expected_type == "string":
        return str(value).strip() if value is not None else None
    return value


def _confidence_for_field(value: Any, expected_type: str) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return "not_found"
    if expected_type == "date" and isinstance(value, str) and not _ISO_DATE.match(value):
        return "invalid_date"
    if expected_type == "array" and not isinstance(value, list):
        return "not_found"
    return "found"


def _chunks_for_progress_emit(chunks: list[dict]) -> list[dict]:
    """Lightweight chunk payloads for SSE (truncated text; scores preserved)."""
    out: list[dict] = []
    for c in chunks:
        t = c.get("text") or ""
        if len(t) > _CHUNK_EMIT_TEXT_LIMIT:
            t = t[:_CHUNK_EMIT_TEXT_LIMIT] + "…"
        pf = c.get("page_full_text") or ""
        if len(pf) > _PAGE_FULL_EMIT_TEXT_LIMIT:
            pf = pf[:_PAGE_FULL_EMIT_TEXT_LIMIT] + "…"
        out.append(
            {
                "chunk_index": c.get("chunk_index"),
                "chunk_id": c.get("chunk_id"),
                "vector_score": c.get("vector_score"),
                "page_numbers": c.get("page_numbers") or [],
                "text": t,
                "page_full_text": pf,
            }
        )
    return out


async def extract_field(
    question: str,
    field: str,
    deal_id: str,
    top_k: int = 9,
    num_ctx: int = 4096,
) -> Any:  # returns (raw_value, llm_raw, json_parse_error)
    chunks = await search_chunks(question=question, deal_id=deal_id, top_k=top_k)
    context = "\n\n---\n\n".join(format_rag_chunk_for_prompt(c) for c in chunks)
    s = get_settings()
    async with httpx.AsyncClient(timeout=None) as client:
        resp = await client.post(
            f"{s.ollama_base_url}/api/chat",
            json={
                "model": s.ollama_extraction_model,
                "stream": False,
                "format": "json",
                "options": {
                    "temperature": 0.0,
                    "num_ctx": num_ctx,
                },
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a legal document parser. "
                            "Extract only the requested field from the context. "
                            "Return a JSON object with a single key called 'value'. "
                            "If the information is not found, return {\"value\": null}. "
                            "Never guess or invent information."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Context:\n\n{context}\n\n"
                            f"Extract this field: {field}\n"
                            f"Question: {question}\n\n"
                            f"Return JSON with key 'value' only."
                        ),
                    },
                ],
            },
        )
        resp.raise_for_status()
        llm_raw = str(resp.json().get("message", {}).get("content", ""))
    body = llm_raw.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
    try:
        result = json.loads(body)
    except json.JSONDecodeError:
        return (None, llm_raw, True)
    if not isinstance(result, dict):
        return (None, llm_raw, True)
    raw_value = result.get("value")
    return (raw_value, llm_raw, False)


async def extract_all_fields(deal_id: str, emit: ProgressEmit = None) -> dict:
    extraction: dict[str, Any] = {
        "parties": {},
        "key_dates": {},
        "project": {},
        "waterfall_rules": [],
        "cure_periods": {},
        "notification_rules": {},
        "extraction_confidence": {},
    }

    total = len(EXTRACTION_QUERIES)
    for idx, query in enumerate(EXTRACTION_QUERIES):
        field = query["field"]
        question = query["question"]
        top_k = query["top_k"]

        chunks = await search_chunks(question=question, deal_id=deal_id, top_k=top_k)
        chunk_emit = _chunks_for_progress_emit(chunks)
        if emit:
            emit(
                {
                    "stage": "extract_question",
                    "status": "running",
                    "field": field,
                    "question": question,
                    "index": idx + 1,
                    "total": total,
                    "message": f"Retrieved {len(chunks)} chunk(s); calling Ollama (no timeout)…",
                    "chunks": chunk_emit,
                }
            )

        value = await extract_field(
            question=query["question"],
            field=field,
            deal_id=deal_id,
            top_k=query["top_k"],
            num_ctx=int(query.get("num_ctx", 4096)),
        )
        raw_value, llm_raw, json_parse_error = value
        expected = query["expected_type"]
        value = _coerce_value(expected, raw_value)
        set_nested(extraction, field, value)
        conf = _confidence_for_field(value, expected)
        extraction["extraction_confidence"][field] = conf
        if emit:
            emit(
                {
                    "stage": "extract_question",
                    "status": "done",
                    "field": field,
                    "question": question,
                    "index": idx + 1,
                    "total": total,
                    "confidence": conf,
                    "chunks": chunk_emit,
                    "llm_raw": llm_raw,
                    "parsed_value": value,
                    "json_parse_error": json_parse_error,
                }
            )

    db = get_db()
    await db.deals.update_one(
        {"deal_id": deal_id},
        {"$set": {"extraction_draft": extraction, "extraction_review_status": "PENDING"}},
    )
    return extraction


def merge_extraction_patch(existing: dict, patch: dict) -> dict:
    out = deepcopy(existing) if existing else {}
    for k, v in patch.items():
        if k == "extraction_confidence":
            continue
        if isinstance(v, dict):
            base = out.get(k)
            if isinstance(base, dict):
                out[k] = merge_extraction_patch(base, v)
            else:
                out[k] = deepcopy(v)
        else:
            out[k] = v
    return out
