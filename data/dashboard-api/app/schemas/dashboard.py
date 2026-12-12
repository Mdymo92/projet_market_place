from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class Summary(BaseModel):
    day: date
    orders_today: int  # orders that earn money (paid, preparing, delivered)
    orders_placed: int = 0
    revenue_today_cents: int
    average_basket_cents: int
    failed_payments: int = 0
    stockout_rate: float | None = None
    sessions: int | None = None
    conversion_rate: float | None = None
    abandoned_carts: int | None = None
    computed_at: datetime
    data_as_of: datetime | None = None  # when the lake computed these figures


class HourPoint(BaseModel):
    hour: datetime
    orders: int
    revenue_cents: int


class TopProduct(BaseModel):
    rank: int
    product_id: int
    product_name: str | None = None
    units: int
    revenue_cents: int


class SimilarProduct(BaseModel):
    rank: int
    product_id: int
    name: str | None = None
    brand: str | None = None
    price_cents: int | None = None
    score: float  # 0..1: 60 % specs, 25 % co-views, 15 % co-purchases
    spec_score: float
    view_score: float
    purchase_score: float
    co_views: int  # sessions that looked at both products (last 30 days)
    co_purchases: int  # paid orders holding both
    reasons: list[str]


class SimilarProducts(BaseModel):
    product_id: int
    items: list[SimilarProduct]
    data_as_of: datetime | None = None  # when the lake computed them


class LowStockLine(BaseModel):
    product_id: int
    product_name: str | None = None
    warehouse_id: int
    warehouse: str | None = None
    quantity: int


class WarehouseLine(BaseModel):
    warehouse_id: int
    warehouse: str
    stored_units: int
    capacity_units: int
    fill_rate: float
    near_saturation: bool
    units_shipped_today: int = 0


class Alert(BaseModel):
    alert_id: str  # deterministic: duplicates are dropped
    type: Literal["low_stock", "payment_failure", "order_spike", "abandoned_cart", "warehouse_saturation"]
    severity: Literal["info", "warning", "critical"]
    message: str
    at: datetime  # event time of what triggered it
    window_start: datetime | None = None
    window_end: datetime | None = None
    context: dict | None = None
    detected_at: datetime | None = None
    latency_ms: float | None = None


class MinuteKpis(BaseModel):
    window_start: datetime
    window_end: datetime
    product_views: int
    add_to_cart: int
    checkouts: int
    orders: int
    revenue_cents: int
    payments: int
    payments_failed: int
    events: int
    avg_ingest_latency_ms: float | None = None
    max_ingest_latency_ms: float | None = None


class ServiceHealth(BaseModel):
    service: str
    status: Literal["ok", "degraded", "down"]
    p95_latency_ms: float | None = None
    error_rate: float | None = None
    requests_per_s: float | None = None


class Indicator(BaseModel):
    id: str
    label: str
    group: Literal["throughput", "latency", "health"]
    unit: Literal["per_s", "ms", "s", "count", "ratio"]
    objective: float | None = None  # highest value allowed
    value: float | None = None  # now
    ok: bool | None = None
    values: list[float | None]  # one per Performance.times


class Performance(BaseModel):
    minutes: int
    step_s: int
    times: list[datetime]
    indicators: list[Indicator]
