"""REST endpoints /v1/orders (contract: contracts/openapi/orders.yaml)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.repositories.order_repository import OrderRepository
from app.schemas.order import OrderCreate, OrderDetail, OrderOut, OrderStatus
from app.security import Principal, require
from app.services.order_service import OrderService

router = APIRouter(prefix="/v1/orders", tags=["orders"])


def get_order_service(session: Session = Depends(get_session)) -> OrderService:
    return OrderService(OrderRepository(session))


@router.get("", response_model=list[OrderOut])
def list_orders(
    _: Principal = Depends(require("orders:read")),
    status: OrderStatus | None = None,
    customer_id: int | None = None,
    limit: int = Query(50, le=200),
    before: datetime | None = None,
    service: OrderService = Depends(get_order_service),
):
    return service.list_orders(status, customer_id, limit, before)


@router.get("/{order_id}", response_model=OrderDetail)
def get_order(
    order_id: int,
    _: Principal = Depends(require("orders:read")),
    service: OrderService = Depends(get_order_service),
):
    return service.get_order(order_id)


@router.post("", status_code=201, response_model=OrderOut)
async def create_order(
    body: OrderCreate,
    _: Principal = Depends(require("orders:create")),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=64),
    service: OrderService = Depends(get_order_service),
):
    return await service.place_order(body, idempotency_key)
