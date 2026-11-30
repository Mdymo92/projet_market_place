"""Access to the inventory schema only (role inventory_svc)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Stock, Warehouse


class StockRepository:
    def __init__(self, session: Session):
        self.session = session

    def warehouses_with_stored_units(self) -> list[tuple[Warehouse, int]]:
        stored = func.coalesce(func.sum(Stock.quantity), 0)
        query = (
            select(Warehouse, stored)
            .outerjoin(Stock, Stock.warehouse_id == Warehouse.id)
            .group_by(Warehouse.id)
            .order_by(Warehouse.id)
        )
        return [(w, int(s)) for w, s in self.session.execute(query)]

    def lines(self, product_id: int | None = None, below: int | None = None) -> list[Stock]:
        query = select(Stock).order_by(Stock.product_id, Stock.warehouse_id)
        if product_id is not None:
            query = query.where(Stock.product_id == product_id)
        if below is not None:
            query = query.where(Stock.quantity < below)
        return list(self.session.scalars(query))

    def lock_lines(self, product_ids: list[int]) -> list[Stock]:
        """SELECT ... FOR UPDATE: two orders cannot take the last unit at the same time."""
        query = select(Stock).where(Stock.product_id.in_(product_ids)).with_for_update()
        return list(self.session.scalars(query))
