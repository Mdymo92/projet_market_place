"""API inputs and outputs, as in contracts/openapi/stock.yaml."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WarehouseOut(BaseModel):
    id: int
    name: str
    capacity_units: int
    stored_units: int
    fill_rate: float  # 0 to 1, stock / capacity
    status: Literal["normal", "near_saturation"]


class StockLine(BaseModel):
    product_id: int
    warehouse_id: int
    quantity: int
    reserved: int | None = None
    updated_at: datetime | None = None


class StockSet(BaseModel):
    warehouse_id: int
    quantity: int = Field(ge=0)


class ReservationItem(BaseModel):
    product_id: int
    quantity: int = Field(ge=1)


class ReservationCreate(BaseModel):
    order_id: int
    items: list[ReservationItem] = Field(min_length=1)


class ReservationOut(BaseModel):
    id: int
    order_id: int
    product_id: int
    warehouse_id: int
    quantity: int
    status: Literal["reserved", "committed", "released"]
