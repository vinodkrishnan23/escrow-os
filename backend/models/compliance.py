from pydantic import BaseModel


class ComplianceEventIn(BaseModel):
    event_type: str
    description: str = ""
