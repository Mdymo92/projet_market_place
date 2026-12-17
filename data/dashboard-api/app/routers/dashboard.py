"""Routes /v1/dashboard (contrat : contracts/openapi/dashboard.yaml)."""

from datetime import date
from functools import lru_cache

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import StreamingResponse

from app.clients.alert_stream import AlertStream
from app.clients.catalog_client import CatalogClient
from app.clients.prometheus_client import PrometheusClient
from app.clients.stock_client import StockClient
from app.repositories.lake_repository import LakeRepository
from app.schemas.dashboard import (
    Alert,
    HourPoint,
    LowStockLine,
    MinuteKpis,
    Performance,
    ServiceHealth,
    SimilarProducts,
    Summary,
    TopProduct,
    WarehouseLine,
)
from app.security import Principal, require
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])


@lru_cache
def _shared() -> tuple:
    # un seul de chaque pour tout le processus : leurs caches et circuit breakers durent d'une requête à l'autre
    return LakeRepository(), StockClient(), CatalogClient(), PrometheusClient()


def shared_lake() -> LakeRepository:
    return _shared()[0]


def get_dashboard_service() -> DashboardService:
    lake, stock, catalog, prometheus = _shared()
    return DashboardService(lake, stock, catalog, prometheus)


Day = Query(None, description="French day, today when left out")


@router.get("/summary", response_model=Summary)
def summary(
    day: date | None = Day,
    _: Principal = Depends(require("dashboard:read")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.summary(day)


@router.get("/daily", response_model=list[Summary])
def daily(
    days: int = Query(7, ge=1, le=90),
    _: Principal = Depends(require("dashboard:read")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.daily(days)


@router.get("/hourly-orders", response_model=list[HourPoint])
def hourly_orders(
    day: date | None = Day,
    _: Principal = Depends(require("dashboard:read")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.hourly_orders(day)


@router.get("/top-products", response_model=list[TopProduct])
async def top_products(
    day: date | None = Day,
    limit: int = Query(10, ge=1, le=10),
    principal: Principal = Depends(require("dashboard:read")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return await service.top_products(principal.token, day, limit)


@router.get("/products/{product_id}/similar", response_model=SimilarProducts)
async def similar_products(
    product_id: int = Path(ge=1),
    limit: int = Query(4, ge=1, le=6),
    principal: Principal = Depends(require("catalog:read")),  # la boutique (clients) les montre aussi
    service: DashboardService = Depends(get_dashboard_service),
):
    return await service.similar_products(principal.token, product_id, limit)


@router.get("/low-stock", response_model=list[LowStockLine])
async def low_stock(
    threshold: int = Query(10, ge=0),
    principal: Principal = Depends(require("dashboard:ops")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return await service.low_stock(principal.token, threshold)


@router.get("/warehouses", response_model=list[WarehouseLine])
async def warehouses(
    principal: Principal = Depends(require("dashboard:ops")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return await service.warehouses(principal.token)


AlertType = Query(
    None, alias="type", pattern="^(low_stock|payment_failure|order_spike|abandoned_cart|warehouse_saturation)$"
)


@router.get("/alerts", response_model=list[Alert])
def alerts(
    limit: int = Query(20, ge=1, le=200),
    alert_type: str | None = AlertType,
    _: Principal = Depends(require("dashboard:ops")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.alerts(limit, alert_type)


def get_alert_stream() -> AlertStream:
    return AlertStream()


@router.get("/alerts/stream")
async def alerts_stream(
    _: Principal = Depends(require("dashboard:ops")),
    stream: AlertStream = Depends(get_alert_stream),
):
    return StreamingResponse(
        DashboardService.sse(stream.alerts()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/realtime", response_model=list[MinuteKpis])
def realtime(
    minutes: int = Query(30, ge=1, le=240),
    _: Principal = Depends(require("dashboard:read")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.realtime(minutes)


@router.get("/services-health", response_model=list[ServiceHealth])
async def services_health(
    _: Principal = Depends(require("observability:read")), service: DashboardService = Depends(get_dashboard_service)
):
    return await service.services_health()


@router.get("/performance", response_model=Performance)
async def performance(
    minutes: int = Query(30, ge=5, le=360),
    _: Principal = Depends(require("observability:read")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return await service.performance(minutes)
