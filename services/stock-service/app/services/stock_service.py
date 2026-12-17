"""Logique métier du service stock.

Taux de remplissage et statut de saturation pour l'onglet Logistique, et les étapes stock du Saga de commande :
  reserve  = verrouiller les lignes de stock des produits (FOR UPDATE, toujours dans le même ordre), vérifier
             l'Idempotency-Key, vérifier chaque ligne, décrémenter, insérer les réservations, le tout en UNE
             transaction.
             Même clé à nouveau -> mêmes réservations (200). Pas assez de stock -> 409 et rien de réservé.
             Un produit est pris dans l'entrepôt qui en a le plus, réparti sur plusieurs si besoin.
  release  = remettre les quantités réservées, statut released (compensation du Saga ; deux fois = aucun effet de plus)
  commit   = statut committed (les unités sont parties : elles ne sont plus en stock ni réservées)
  set      = créer ou fixer une ligne de stock (nouveau produit, réassort, inventaire)
  remove   = retirer les lignes vides d'un produit supprimé du catalogue (jamais commandé : aucune réservation)
Chaque mouvement écrit un événement stock_changed dans l'outbox (topic inventory, clé warehouse_id) dans la même
transaction, publié dans Kafka par le relais (app/core/events.py).
"""

from collections import defaultdict

from app.core.config import get_settings
from app.core.events import new_event
from app.exceptions import Conflict, NotFound
from app.repositories.stock_repository import StockRepository
from app.schemas.stock import ReservationCreate, ReservationOut, StockLine, StockSet, WarehouseOut

PRODUCER = "stock"


def allocate(lines: list, quantity: int) -> list[tuple[object, int]]:
    """Choisit les lignes qui donnent `quantity` unités : l'entrepôt le plus plein d'abord. [] s'il n'y en a pas
    assez."""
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
        """Le catalogue a supprimé un produit jamais commandé : ses lignes vides partent aussi, sinon elles restent
        comme lignes sans nom
        dans la liste de stock bas. Refusé si une unité ou une réservation serait perdue ; pas d'événement (aucune
        quantité ne bouge)."""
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
        """Renvoie (réservations, créées). créées=False : la clé était déjà utilisée, rien de changé."""
        wanted: dict[int, int] = defaultdict(int)
        for item in body.items:
            wanted[item.product_id] += item.quantity
        lines = self.repository.lock_lines(sorted(wanted))
        # vérifiée après le verrou : une deuxième demande identique attend ici que la première ait committé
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
                self.repository.rollback()  # libère les verrous, rien de réservé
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
        """Compensation du Saga : remettre ce qui est encore réservé. Les lignes déjà libérées sont laissées telles
        quelles."""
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
        """Dernière étape du Saga : la commande est payée, les unités réservées sont vendues."""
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
