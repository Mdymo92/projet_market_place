"""/v1/inventory : lignes de stock et réservations (contrat : contracts/openapi/stock.yaml)."""

from fastapi import APIRouter, Depends, Header, Response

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


@router.delete("/{product_id}", status_code=204)
def remove_product(
    product_id: int,
    _: Principal = Depends(require("stock:write")),
    service: StockService = Depends(get_stock_service),
):
    service.remove_product(product_id)
    return Response(status_code=204)


@router.post("/reservations", status_code=201, response_model=list[ReservationOut])
def reserve(
    body: ReservationCreate,
    response: Response,
    _: Principal = Depends(require("stock:reserve")),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=80),
    service: StockService = Depends(get_stock_service),
):
    reservations, created = service.reserve(body, idempotency_key)
    if not created:
        response.status_code = 200  # même clé à nouveau : mêmes réservations, rien de changé
    return reservations


@router.post("/reservations/{order_id}/release", response_model=list[ReservationOut])
def release(
    order_id: int,
    _: Principal = Depends(require("stock:reserve")),
    service: StockService = Depends(get_stock_service),
):
    return service.release(order_id)


@router.post("/reservations/{order_id}/commit", response_model=list[ReservationOut])
def commit(
    order_id: int,
    _: Principal = Depends(require("stock:reserve")),
    service: StockService = Depends(get_stock_service),
):
    return service.commit(order_id)
