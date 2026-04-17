from pydantic import BaseModel


class DepositIn(BaseModel):
    amount: float
