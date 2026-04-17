from pydantic import BaseModel, Field


class RejectBody(BaseModel):
    comment: str = Field(..., min_length=1)
