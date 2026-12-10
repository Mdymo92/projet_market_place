"""The order Saga: reserve stock -> pay -> confirm, or compensate; and how it survives a dependency down.

Database and services are fakes (tests/fakes.py) that follow the rules of the real ones. Each test was
checked against a broken Saga (no release on refusal, no idempotent key, finish twice): it fails then.
"""

import json
from pathlib import Path

import jsonschema
import pytest

from tests.fakes import FakeAuth, FakeCatalog, FakePayment, FakeRepository, FakeStock

ORDER_CONTRACT = json.loads((Path(__file__).resolve().parents[3] / "contracts/events/order.json").read_text())


@pytest.fixture
def saga(client, token):
    from app.main import app
    from app.routers.orders import get_order_service
    from app.services.order_service import OrderService, SagaClients

    world = type("World", (), {})()
    world.repo, world.stock, world.payment = FakeRepository(), FakeStock(), FakePayment()
    world.clients = SagaClients(FakeAuth(), FakeCatalog(), world.stock, world.payment)
    app.dependency_overrides[get_order_service] = lambda: OrderService(world.repo, clients=world.clients)

    def post(items, key="saga-key-0001", customer_id=1):
        body = {"customer_id": customer_id, "items": [{"product_id": p, "quantity": q} for p, q in items]}
        return client.post("/v1/orders", json=body, headers=token("admin") | {"Idempotency-Key": key})

    world.post = post
    yield world
    app.dependency_overrides.clear()


def test_paid_order_reserves_pays_and_commits(saga):
    r = saga.post([(1, 2), (2, 1)])
    assert r.status_code == 201
    order = r.json()
    assert (order["status"], order["total_cents"]) == ("paid", 2 * 3999 + 4999)  # prices from the catalog
    assert saga.stock.stock[1] == 8 and saga.stock.reservations[order["id"]]["status"] == "committed"
    assert saga.repo.steps(order["id"]) == [("reserve_stock", "ok"), ("pay", "ok"), ("confirm", "ok")]
    assert [e["event_type"] for e in saga.repo.events] == ["order_created", "order_paid"]


def test_refused_payment_releases_the_stock(saga):
    r = saga.post([(3, 2)])  # 2 x 159.99 EUR = 319.98 EUR, above the 200 EUR limit
    assert (r.status_code, r.json()["status"]) == (201, "payment_failed")
    assert saga.stock.stock[3] == 10  # compensation: the 2 units are back
    assert saga.repo.steps(r.json()["id"]) == [
        ("reserve_stock", "ok"),
        ("pay", "failed"),
        ("release_stock", "compensated"),
    ]
    assert saga.repo.events[-1]["event_type"] == "order_payment_failed"


def test_not_enough_stock_cancels_without_paying(saga):
    r = saga.post([(1, 11)])
    assert r.status_code == 409
    assert "cancelled" in r.json()["detail"]
    order = saga.repo.orders[-1]
    assert order.status == "cancelled" and saga.payment.calls == 0 and saga.stock.stock[1] == 10
    assert saga.repo.events[-1]["event_type"] == "order_cancelled"


def test_same_key_returns_the_same_order(saga):
    first = saga.post([(1, 1)])
    again = saga.post([(1, 1)])
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["id"] == first.json()["id"]
    assert saga.stock.stock[1] == 9 and len(saga.payment.payments) == 1  # one reservation, one payment


def test_key_of_another_customer_is_refused(saga):
    saga.post([(1, 1)], customer_id=1)
    assert saga.post([(1, 1)], customer_id=2).status_code == 409


def test_unknown_or_inactive_product_writes_nothing(saga):
    assert saga.post([(99, 1)]).status_code == 422
    assert saga.post([(4, 1)], key="saga-key-0002").status_code == 422
    assert saga.repo.keys == {} and saga.stock.calls == []


def test_catalog_down_answers_503_and_writes_nothing(saga):
    saga.clients.catalog.down = True
    r = saga.post([(1, 1)])
    assert (r.status_code, r.json()["code"]) == (503, "dependency_unavailable")
    assert saga.repo.keys == {}


def test_payment_down_keeps_the_order_pending_then_the_same_post_resumes_it(saga):
    saga.payment.down = True
    r = saga.post([(1, 1)])
    assert r.status_code == 503
    order = saga.repo.orders[-1]
    assert order.status == "pending" and saga.stock.stock[1] == 9  # reserved, not lost, not paid
    assert saga.repo.steps(order.id)[-1] == ("pay", "failed")

    saga.payment.down = False
    again = saga.post([(1, 1)])  # the client retries with the same key
    assert (again.status_code, again.json()["status"]) == (200, "paid")
    assert saga.stock.stock[1] == 9  # the replayed reservation did not take a second unit
    assert [e["event_type"] for e in saga.repo.events].count("order_paid") == 1


def test_recovery_task_ends_a_stuck_order(saga):
    import asyncio

    from app.services.order_service import recover_stuck_orders

    saga.stock.down = True
    saga.post([(1, 1)])
    order = saga.repo.orders[-1]
    assert order.status == "pending"
    assert asyncio.run(recover_stuck_orders(saga.repo, saga.clients, 0)) == 0  # stock still down: waits
    saga.stock.down = False
    assert asyncio.run(recover_stuck_orders(saga.repo, saga.clients, 0)) == 1
    assert order.status == "paid" and saga.stock.stock[1] == 9 and len(saga.payment.payments) == 1


def test_order_events_follow_the_contract(saga):
    saga.post([(1, 1)])
    saga.post([(3, 2)], key="saga-key-0003")
    saga.post([(1, 15)], key="saga-key-0004")  # not enough stock
    assert len(saga.repo.events) == 6
    for event in saga.repo.events:
        jsonschema.validate(event, ORDER_CONTRACT)


def test_every_answer_names_the_instance(client):
    """Two instances run behind Kong: the X-Instance header says which one answered (failover test)."""
    resp = client.get("/health")
    assert resp.headers["X-Instance"] == "orders"
