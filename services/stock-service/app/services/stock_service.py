"""Business logic of the stock service.

Fill rate and saturation status for the tab Logistique, and the stock steps of the order Saga:
  reserve  = lock the stock lines of the products (FOR UPDATE, always in the same order), check the
             Idempotency-Key, check every line, decrement, insert the reservations, all in ONE transaction.
             Same key again -> same reservations (200). Not enough stock -> 409 and nothing reserved.
             A product is taken from the warehouse that holds the most of it, split over several if needed.
  release  = put the reserved quantities back, status released (Saga compensation; twice = no extra effect)
  commit   = status committed (the units have left: they are no longer in stock nor reserved)
  set      = create or set a stock line (new product, restock, inventory count)
  remove   = drop the empty lines of a product deleted from the catalog (never ordered: no reservation)
Every movement writes a stock_changed event in the outbox (topic inventory, key warehouse_id) in the same
transaction, published to Kafka by the relay (app/core/events.py).
"""

from collections import defaultdict

from app.core.config import get_settings
from app.core.events import new_event
from app.exceptions import Conflict, NotFound
from app.repositories.stock_repository import StockRepository
from app.schemas.stock import ReservationCreate, ReservationOut, StockLine, StockSet, WarehouseOut

PRODUCER = "stock"


def allocate(lines: list, quantity: int) -> list[tuple[object, int]]:
    """Pick the lines that give `quantity` units: fullest warehouse first. [] if there is not enough."""
    picked, missing = [], quantity
    for line in sorted(lines, key=lambda s: (-s.quantity, s.warehouse_id)):
        if missing == 0:
            break
        take = min(line.quantity, missing)
        if take > 0:
            picked.append((line, take))
            missing -= take
    return picked if missing == 0 else []


def stock_event(event_type: str, line, delta: int, order_id: int | None) -> dict:
    payload = {
        "product_id": line.product_id,
        "warehouse_id": line.warehouse_id,
        "delta": delta,
        "quantity_after": line.quantity,
        "order_id": order_id,
    }
    return new_event(event_type, PRODUCER, payload)


def to_out(r) -> ReservationOut:
    return ReservationOut(
        id=r.id,
        order_id=r.order_id,
        product_id=r.product_id,
        warehouse_id=r.warehouse_id,
        quantity=r.quantity,
        status=r.status,
    )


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

    def set_stock(self, product_id: int, body: StockSet) -> StockLine:
        if self.repository.warehouse(body.warehouse_id) is None:
            raise NotFound(f"warehouse {body.warehouse_id} not found")
        line = self.repository.lock_line(product_id, body.warehouse_id) or self.repository.add_line(
            product_id, body.warehouse_id
        )
        delta = body.quantity - line.quantity
        line.quantity = body.quantity
        self.repository.touch(line)
        if delta:
            self.repository.publish(line.warehouse_id, stock_event("stock_adjusted", line, delta, None))
        self.repository.commit()
        return StockLine(
            product_id=line.product_id,
            warehouse_id=line.warehouse_id,
            quantity=line.quantity,
            updated_at=line.updated_at,
        )

    def remove_product(self, product_id: int) -> None:
        """The catalog deleted a product never ordered: its empty lines go too, or they stay as nameless rows
        in the low stock list. Refused if a unit or a reservation would be lost; no event (no quantity moves)."""
        lines = self.repository.lock_lines([product_id])
        full = [s for s in lines if s.quantity > 0]
        if full:
            self.repository.rollback()
            units = sum(s.quantity for s in full)
            raise Conflict(f"product {product_id} still has {units} units in stock: set them to 0 first")
        if self.repository.has_reservations(product_id):
            self.repository.rollback()
            raise Conflict(f"product {product_id} has reservations: it was ordered, archive it instead")
        self.repository.delete_lines(lines)
        self.repository.commit()

    def reserve(self, body: ReservationCreate, idempotency_key: str) -> tuple[list[ReservationOut], bool]:
        """Returns (reservations, created). created=False: the key was already used, nothing changed."""
        wanted: dict[int, int] = defaultdict(int)
        for item in body.items:
            wanted[item.product_id] += item.quantity
        lines = self.repository.lock_lines(sorted(wanted))
        # checked after the lock: a second identical request waits here until the first one has committed
        already = self.repository.reservations_by_key(idempotency_key)
        if already:
            self.repository.rollback()
            return [to_out(r) for r in already], False

        by_product = defaultdict(list)
        for line in lines:
            by_product[line.product_id].append(line)
        plan = []
        for product_id, quantity in sorted(wanted.items()):
            picked = allocate(by_product[product_id], quantity)
            if not picked:
                available = sum(s.quantity for s in by_product[product_id])
                self.repository.rollback()  # releases the locks, nothing reserved
                raise Conflict(f"not enough stock for product {product_id}: asked {quantity}, available {available}")
            plan.extend(picked)

        reservations = []
        for line, quantity in plan:
            line.quantity -= quantity
            self.repository.touch(line)
            reservations.append(self.repository.add_reservation(body.order_id, line, quantity, idempotency_key))
            self.repository.publish(line.warehouse_id, stock_event("stock_reserved", line, -quantity, body.order_id))
        self.repository.commit()
        return [to_out(r) for r in reservations], True

    def release(self, order_id: int) -> list[ReservationOut]:
        """Saga compensation: put back what is still reserved. Already released lines are left as they are."""
        reservations = self.repository.reservations_of_order(order_id, lock=True)
        if any(r.status == "committed" for r in reservations):
            self.repository.rollback()
            raise Conflict(f"order {order_id}: stock already committed, it cannot be released")
        for r in sorted(reservations, key=lambda r: (r.product_id, r.warehouse_id)):
            if r.status != "reserved":
                continue
            line = self.repository.lock_line(r.product_id, r.warehouse_id)
            line.quantity += r.quantity
            r.status = "released"
            self.repository.touch(line, r)
            self.repository.publish(line.warehouse_id, stock_event("stock_released", line, r.quantity, order_id))
        self.repository.commit()
        return [to_out(r) for r in reservations]

    def commit(self, order_id: int) -> list[ReservationOut]:
        """Saga final step: the order is paid, the reserved units are sold."""
        reservations = self.repository.reservations_of_order(order_id, lock=True)
        if not reservations:
            self.repository.rollback()
            raise NotFound(f"order {order_id} has no reservation")
        if any(r.status == "released" for r in reservations):
            self.repository.rollback()
            raise Conflict(f"order {order_id}: stock already released, it cannot be committed")
        for r in sorted(reservations, key=lambda r: (r.product_id, r.warehouse_id)):
            if r.status != "reserved":
                continue
            r.status = "committed"
            self.repository.touch(r)
            line = self.repository.lock_line(r.product_id, r.warehouse_id)
            self.repository.publish(line.warehouse_id, stock_event("stock_committed", line, 0, order_id))
        self.repository.commit()
        return [to_out(r) for r in reservations]
