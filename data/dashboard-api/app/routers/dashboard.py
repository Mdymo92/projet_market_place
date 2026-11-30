"""/v1/dashboard endpoints (contract: contracts/openapi/dashboard.yaml)."""

from fastapi import APIRouter, Depends

from app.repositories.lake_repository import LakeRepository
from app.schemas.dashboard import Alert, ServiceHealth, Summary
from app.security import Principal, require
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])


def get_dashboard_service() -> DashboardService:
    return DashboardService(LakeRepository())


@router.get("/summary", response_model=Summary)
def summary(
    _: Principal = Depends(require("dashboard:read")), service: DashboardService = Depends(get_dashboard_service)
):
    return service.summary()


@router.get("/hourly-orders")
def hourly_orders(
    _: Principal = Depends(require("dashboard:read")), service: DashboardService = Depends(get_dashboard_service)
):
    return service.hourly_orders()


@router.get("/low-stock")
def low_stock(
    _: Principal = Depends(require("dashboard:ops")),
    threshold: int = 10,
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.low_stock(threshold)


@router.get("/alerts", response_model=list[Alert])
def alerts(
    _: Principal = Depends(require("dashboard:ops")),
    limit: int = 20,
    service: DashboardService = Depends(get_dashboard_service),
):
    return service.alerts(limit)


@router.get("/alerts/stream")
def alerts_stream(
    _: Principal = Depends(require("dashboard:ops")), service: DashboardService = Depends(get_dashboard_service)
):
    return service.alerts_stream()


@router.get("/services-health", response_model=list[ServiceHealth])
def services_health(
    _: Principal = Depends(require("observability:read")), service: DashboardService = Depends(get_dashboard_service)
):
    return service.services_health()
