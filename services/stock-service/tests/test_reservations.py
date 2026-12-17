"""Étapes stock du Saga de commande : réserver tout ou rien, clé idempotente, libérer, confirmer, événements.

Le repository est un faux en mémoire ; le verrouillage lui-même (SELECT ... FOR UPDATE) est vérifié sur la vraie
base par le test de charge (ci/load), qui vend les dernières unités d'un produit à beaucoup d'acheteurs en même temps.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from app.exceptions import Conflict
from app.schemas.stock import ReservationCreate, StockSet
from app.services.stock_service import StockService, allocate

CONTRACT = json.loads((Path(__file__).resolve().parents[3] / "contracts/events/stock_changed.json").read_text())


def line(product_id, warehouse_id, quantity):
    return SimpleNamespace(product_id=product_id, warehouse_id=warehouse_id, quantity=quantity, updated_at=None)


class FakeRepository:
    def __init__(self):
        self.stock = [line(1, 1, 3), line(1, 2, 5), line(2, 1, 1)]
        self.reservations, self.events, self.commits, self.rollbacks = [], [], 0, 0

    def lock_lines(self, product_ids):
        return [s for s in self.stock if s.product_id in product_ids]

    def lock_line(self, product_id, warehouse_id):
        return next((s for s in self.stock if (s.product_id, s.warehouse_id) == (product_id, warehouse_id)), None)

    def warehouse(self, warehouse_id):
        return SimpleNamespace(id=warehouse_id) if warehouse_id in (1, 2, 3) else None

    def add_line(self, product_id, warehouse_id):
        self.stock.append(line(product_id, warehouse_id, 0))
        return self.stock[-1]

    def reservations_by_key(self, key):
        return [r for r in self.reservations if r.idempotency_key == key]

    def reservations_of_order(self, order_id, lock=False):
        return [r for r in self.reservations if r.order_id == order_id]

    def add_reservation(self, order_id, s, quantity, key):
        r = SimpleNamespace(
            id=len(self.reservations) + 1,
            order_id=order_id,
            product_id=s.product_id,
            warehouse_id=s.warehouse_id,
            quantity=quantity,
            status="reserved",
            idempotency_key=key,
        )
        self.reservations.append(r)
        return r

    def has_reservations(self, product_id):
        return any(r.product_id == product_id for r in self.reservations)

    def delete_lines(self, lines):
        self.stock = [s for s in self.stock if s not in lines]

    def touch(self, *rows):
        pass

    def publish(self, warehouse_id, event):
        self.events.append((warehouse_id, event))

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def qty(repo, product_id, warehouse_id):
    return repo.lock_line(product_id, warehouse_id).quantity


@pytest.fixture
def repo():
    return FakeRepository()


def reserve(repo, items, key="order-1:reserve", order_id=1):
    body = ReservationCreate(order_id=order_id, items=[{"product_id": p, "quantity": q} for p, q in items])
    return StockService(repo).reserve(body, key)


def test_allocate_takes_the_fullest_warehouse_first_and_splits():
    lines = [line(1, 1, 3), line(1, 2, 5)]
    assert [(s.warehouse_id, q) for s, q in allocate(lines, 4)] == [(2, 4)]
    assert [(s.warehouse_id, q) for s, q in allocate(lines, 7)] == [(2, 5), (1, 2)]
    assert allocate(lines, 9) == []


def test_reserve_decrements_and_publishes(repo):
    out, created = reserve(repo, [(1, 7), (2, 1)])
    assert created and [(r.product_id, r.warehouse_id, r.quantity) for r in out] == [(1, 2, 5), (1, 1, 2), (2, 1, 1)]
    assert (qty(repo, 1, 1), qty(repo, 1, 2), qty(repo, 2, 1)) == (1, 0, 0)
    assert [e["event_type"] for _, e in repo.events] == ["stock_reserved"] * 3
    assert repo.events[0][1]["payload"] == {
        "product_id": 1,
        "warehouse_id": 2,
        "delta": -5,
        "quantity_after": 0,
        "order_id": 1,
    }


def test_reserve_is_all_or_nothing(repo):
    with pytest.raises(Conflict):
        reserve(repo, [(1, 1), (2, 2)])  # le produit 2 n'a qu'une unité
    assert (qty(repo, 1, 1), qty(repo, 1, 2), qty(repo, 2, 1)) == (3, 5, 1)
    assert repo.reservations == [] and repo.events == [] and repo.commits == 0


def test_same_key_gives_the_same_reservations(repo):
    first, _ = reserve(repo, [(1, 2)])
    again, created = reserve(repo, [(1, 2)])
    assert not created and again == first
    assert qty(repo, 1, 2) == 3  # prise une fois


def test_release_puts_back_once(repo):
    reserve(repo, [(1, 7)])
    service = StockService(repo)
    service.release(1)
    service.release(1)  # compensation envoyée deux fois
    assert (qty(repo, 1, 1), qty(repo, 1, 2)) == (3, 5)
    assert [e["event_type"] for _, e in repo.events].count("stock_released") == 2  # une par ligne, pas par appel


def test_commit_after_release_is_refused(repo):
    reserve(repo, [(1, 1)])
    service = StockService(repo)
    service.release(1)
    with pytest.raises(Conflict):
        service.commit(1)


def test_commit_keeps_the_quantity(repo):
    reserve(repo, [(1, 1)])
    out = StockService(repo).commit(1)
    assert out[0].status == "committed" and qty(repo, 1, 2) == 4


def test_set_stock_publishes_the_difference(repo):
    StockService(repo).set_stock(1, StockSet(warehouse_id=1, quantity=10))
    assert repo.events[-1][1]["event_type"] == "stock_adjusted" and repo.events[-1][1]["payload"]["delta"] == 7


def test_stock_events_follow_the_contract(repo):
    reserve(repo, [(1, 7)])
    StockService(repo).release(1)
    reserve(repo, [(1, 1)], key="order-2:reserve", order_id=2)
    StockService(repo).commit(2)
    StockService(repo).set_stock(9, StockSet(warehouse_id=3, quantity=4))
    assert len(repo.events) == 7
    for _, event in repo.events:
        jsonschema.validate(event, CONTRACT)


def test_remove_product_drops_its_empty_lines_only(repo):
    StockService(repo).set_stock(9, StockSet(warehouse_id=1, quantity=0))
    StockService(repo).set_stock(9, StockSet(warehouse_id=2, quantity=0))
    events = len(repo.events)
    StockService(repo).remove_product(9)
    assert [s.product_id for s in repo.stock] == [1, 1, 2]
    assert len(repo.events) == events  # rien n'a bougé : pas d'événement
    StockService(repo).remove_product(9)  # plus rien : pas d'erreur


def test_remove_product_refuses_to_lose_units_or_reservations(repo):
    with pytest.raises(Conflict, match="units"):
        StockService(repo).remove_product(1)
    StockService(repo).set_stock(2, StockSet(warehouse_id=1, quantity=0))
    reserve(repo, [(1, 1)])
    repo.reservations[0].product_id = 2  # une réservation du produit 2, dont la ligne est maintenant vide
    with pytest.raises(Conflict, match="reservations"):
        StockService(repo).remove_product(2)
    assert len(repo.stock) == 3 and repo.rollbacks == 2
