"""Entrées et sorties de l'API, comme dans contracts/openapi/orders.yaml."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

OrderStatus = Literal["pending", "paid", "preparing", "payment_failed", "delivered", "cancelled"]


class OrderItemIn(BaseModel):
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=20)


class OrderCreate(BaseModel):
    # obligatoire pour le personnel et les comptes de service ; un client commande pour lui-même
    customer_id: int | None = None
    items: list[OrderItemIn] = Field(min_length=1)


class OrderItemOut(OrderItemIn):
    unit_price_cents: int


class OrderOut(BaseModel):
    id: int
    reference: str
    customer_id: int
    customer_name: str | None = None
    status: OrderStatus
    total_cents: int
    created_at: datetime


class SagaStepOut(BaseModel):
    step: Literal["reserve_stock", "pay", "release_stock", "confirm"]
    outcome: Literal["ok", "failed", "compensated"]
    detail: str | None = None
    at: datetime


class OrderDetail(OrderOut):
    items: list[OrderItemOut] = []
    saga: list[SagaStepOut] = []
