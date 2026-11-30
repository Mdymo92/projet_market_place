from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class PaymentCreate(BaseModel):
    order_id: int
    amount_cents: int = Field(ge=0)


class PaymentOut(BaseModel):
    id: int
    order_id: int
    amount_cents: int
    status: Literal["succeeded", "failed", "refunded"]
    failure_reason: str | None = None
    created_at: datetime
