from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class Summary(BaseModel):
    orders_today: int
    revenue_today_cents: int
    average_basket_cents: int
    stockout_rate: float
    computed_at: datetime


class Alert(BaseModel):
    alert_id: str  # deterministic: duplicates are dropped
    type: Literal["low_stock", "payment_failure", "order_spike", "abandoned_cart", "warehouse_saturation"]
    severity: Literal["info", "warning", "critical"]
    message: str
    at: datetime


class ServiceHealth(BaseModel):
    service: str
    status: Literal["ok", "degraded", "down"]
    p95_latency_ms: float | None = None
    error_rate: float | None = None
    requests_per_s: float | None = None
