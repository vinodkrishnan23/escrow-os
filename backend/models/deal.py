"""Pydantic models for API bodies — extend as needed."""

from pydantic import BaseModel, Field


class DealCreate(BaseModel):
    deal_name: str = Field(..., min_length=1)
    description: str | None = None
