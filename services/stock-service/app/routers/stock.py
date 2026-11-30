"""/v1/inventory: stock lines and reservations (contract: contracts/openapi/stock.yaml)."""

from fastapi import APIRouter, Depends, Header

from app.routers.warehouses import get_stock_service
from app.schemas.stock import ReservationCreate, ReservationOut, StockLine, StockSet
from app.security import Principal, require
from app.services.stock_service import StockService

router = APIRouter(prefix="/v1/inventory", tags=["stock"])


@router.get("/stock", response_model=list[StockLine])
def list_stock(
    _: Principal = Depends(require("stock:read")),
    product_id: int | None = None,
    below: int | None = None,
    service: StockService = Depends(get_stock_service),
):
    return service.stock_lines(product_id, below)


@router.put("/{product_id}", response_model=StockLine)
def set_stock(
    product_id: int,
    body: StockSet,
    _: Principal = Depends(require("stock:write")),
    service: StockService = Depends(get_stock_service),
):
    return service.set_stock(product_id, body)


@router.post("/reservations", status_code=201, response_model=list[ReservationOut])
def reserve(
    body: ReservationCreate,
    _: Principal = Depends(require("stock:reserve")),
    idempotency_key: str = Header(alias="Idempotency-Key"),
    service: StockService = Depends(get_stock_service),
):
    return service.reserve(body, idempotency_key)


@router.post("/reservations/{order_id}/release")
def release(
    order_id: int,
    _: Principal = Depends(require("stock:reserve")),
    service: StockService = Depends(get_stock_service),
):
    return service.release(order_id)


@router.post("/reservations/{order_id}/commit")
def commit(
    order_id: int,
    _: Principal = Depends(require("stock:reserve")),
    service: StockService = Depends(get_stock_service),
):
    return service.commit(order_id)
