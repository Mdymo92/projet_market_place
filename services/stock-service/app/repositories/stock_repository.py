"""Accès au schéma inventory seulement (rôle inventory_svc)."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.events import add_event
from app.models import Reservation, Stock, Warehouse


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
        """SELECT ... FOR UPDATE : deux commandes ne peuvent pas prendre la dernière unité en même temps.

        Toujours dans le même ordre (produit, entrepôt) : deux demandes qui verrouillent les mêmes lignes ne peuvent
        pas s'interbloquer.
        """
        query = (
            select(Stock)
            .where(Stock.product_id.in_(product_ids))
            .order_by(Stock.product_id, Stock.warehouse_id)
            .with_for_update()
        )
        return list(self.session.scalars(query))

    def lock_line(self, product_id: int, warehouse_id: int) -> Stock | None:
        query = select(Stock).where(Stock.product_id == product_id, Stock.warehouse_id == warehouse_id)
        return self.session.scalars(query.with_for_update()).first()

    def warehouse(self, warehouse_id: int) -> Warehouse | None:
        return self.session.get(Warehouse, warehouse_id)

    def add_line(self, product_id: int, warehouse_id: int) -> Stock:
        line = Stock(product_id=product_id, warehouse_id=warehouse_id, quantity=0)
        self.session.add(line)
        return line

    def has_reservations(self, product_id: int) -> bool:
        query = select(Reservation.id).where(Reservation.product_id == product_id).limit(1)
        return self.session.scalars(query).first() is not None

    def delete_lines(self, lines: list[Stock]) -> None:
        for line in lines:
            self.session.delete(line)

    def reservations_by_key(self, key: str) -> list[Reservation]:
        query = select(Reservation).where(Reservation.idempotency_key == key).order_by(Reservation.id)
        return list(self.session.scalars(query))

    def reservations_of_order(self, order_id: int, lock: bool = False) -> list[Reservation]:
        query = select(Reservation).where(Reservation.order_id == order_id).order_by(Reservation.id)
        return list(self.session.scalars(query.with_for_update() if lock else query))

    def add_reservation(self, order_id: int, line: Stock, quantity: int, key: str) -> Reservation:
        reservation = Reservation(
            order_id=order_id,
            product_id=line.product_id,
            warehouse_id=line.warehouse_id,
            quantity=quantity,
            status="reserved",
            idempotency_key=key,
        )
        self.session.add(reservation)
        return reservation

    def touch(self, *rows) -> None:
        now = datetime.now(UTC)
        for row in rows:
            row.updated_at = now

    def publish(self, warehouse_id: int, event: dict) -> None:
        """Événement de stock dans l'outbox (topic inventory, clé warehouse_id), même transaction que le changement."""
        add_event(self.session, "inventory", warehouse_id, event)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
