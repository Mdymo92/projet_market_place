"""GET /v1/warehouses : taux de remplissage de chaque entrepôt (onglet Logistique)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.repositories.stock_repository import StockRepository
from app.schemas.stock import WarehouseOut
from app.security import Principal, require
from app.services.stock_service import StockService

router = APIRouter(prefix="/v1/warehouses", tags=["warehouses"])


def get_stock_service(session: Session = Depends(get_session)) -> StockService:
    return StockService(StockRepository(session))


@router.get("", response_model=list[WarehouseOut])
def list_warehouses(
    _: Principal = Depends(require("stock:read")),
    service: StockService = Depends(get_stock_service),
):
    return service.warehouses()
