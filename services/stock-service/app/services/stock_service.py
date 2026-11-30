"""Business logic of the stock service (owner: Philip).

Fill rate and saturation status are implemented (tab Logistique). Reservations are TODO:
  reserve  = lock the stock lines (FOR UPDATE), check every line, decrement, insert reservations, all in ONE
             transaction; same Idempotency-Key -> same result; not enough stock -> 409 and nothing reserved
  release  = add the quantities back, status released (no effect if already released)
  commit   = status committed
Every change publishes a stock_changed event to Kafka (topic inventory, key warehouse_id).
"""

from app.core.config import get_settings
from app.exceptions import NotImplementedYet
from app.repositories.stock_repository import StockRepository
from app.schemas.stock import ReservationCreate, StockLine, StockSet, WarehouseOut


class StockService:
    def __init__(self, repository: StockRepository):
        self.repository = repository

    def warehouses(self) -> list[WarehouseOut]:
        threshold = get_settings().saturation_threshold
        result = []
        for warehouse, stored in self.repository.warehouses_with_stored_units():
            rate = round(stored / warehouse.capacity_units, 4)
            result.append(
                WarehouseOut(
                    id=warehouse.id,
                    name=warehouse.name,
                    capacity_units=warehouse.capacity_units,
                    stored_units=stored,
                    fill_rate=rate,
                    status="near_saturation" if rate > threshold else "normal",
                )
            )
        return result

    def stock_lines(self, product_id: int | None, below: int | None) -> list[StockLine]:
        return [
            StockLine(
                product_id=s.product_id, warehouse_id=s.warehouse_id, quantity=s.quantity, updated_at=s.updated_at
            )
            for s in self.repository.lines(product_id, below)
        ]

    def set_stock(self, product_id: int, body: StockSet):
        raise NotImplementedYet("create or set a stock line + stock_adjusted event")

    def reserve(self, body: ReservationCreate, idempotency_key: str):
        raise NotImplementedYet("reserve stock (all or nothing, idempotent)")

    def release(self, order_id: int):
        raise NotImplementedYet("release reserved stock (Saga compensation)")

    def commit(self, order_id: int):
        raise NotImplementedYet("commit the reservation")
