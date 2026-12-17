"""Routes REST /v1/orders (contrat : contracts/openapi/orders.yaml)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query, Response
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
async def list_orders(
    principal: Principal = Depends(require("orders:read", "orders:read_own")),
    status: OrderStatus | None = None,
    customer_id: int | None = None,
    product_id: int | None = None,
    limit: int = Query(50, le=200),
    before: datetime | None = None,
    service: OrderService = Depends(get_order_service),
):
    return await service.list_orders(principal, status, customer_id, limit, before, product_id)


@router.get("/{order_id}", response_model=OrderDetail)
async def get_order(
    order_id: int,
    principal: Principal = Depends(require("orders:read", "orders:read_own")),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_order(principal, order_id)


@router.post("", status_code=201, response_model=OrderOut)
async def create_order(
    body: OrderCreate,
    response: Response,
    principal: Principal = Depends(require("orders:create")),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=64),
    service: OrderService = Depends(get_order_service),
):
    order, created = await service.place_order(principal, body, idempotency_key)
    if not created:
        response.status_code = 200  # même clé à nouveau : la commande existante, rien de créé
    return order
