"""/v1/dashboard endpoints (contract: contracts/openapi/dashboard.yaml)."""

from datetime import date
from functools import lru_cache

from fastapi import APIRouter, Depends, Query

from app.clients.catalog_client import CatalogClient
from app.clients.prometheus_client import PrometheusClient
from app.clients.stock_client import StockClient
from app.repositories.lake_repository import LakeRepository
from app.schemas.dashboard import Alert, HourPoint, LowStockLine, ServiceHealth, Summary, TopProduct, WarehouseLine
from app.security import Principal, require
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])


@lru_cache
def _shared() -> tuple:
    # one of each for the whole process: their caches and circuit breakers last between requests
    return LakeRepository(), StockClient(), CatalogClient(), PrometheusClient()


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


@router.get("/alerts", response_model=list[Alert])
def alerts(
    limit: int = 20,
    _: Principal = Depends(require("dashboard:ops")),
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.alerts(limit)


@router.get("/alerts/stream")
def alerts_stream(
    _: Principal = Depends(require("dashboard:ops")), service: DashboardService = Depends(get_dashboard_service)
):
    return service.alerts_stream()


@router.get("/services-health", response_model=list[ServiceHealth])
async def services_health(
    _: Principal = Depends(require("observability:read")), service: DashboardService = Depends(get_dashboard_service)
):
    return await service.services_health()
