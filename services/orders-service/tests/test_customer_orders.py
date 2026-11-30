"""Teacher's note on authentication: a customer only reads and creates their own orders.

The database and the auth service are replaced by fakes, so these tests check the rule itself.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

ORDER = {"items": [{"product_id": 1, "quantity": 1}]}
KEY = {"Idempotency-Key": "test-key-0002"}
NOW = datetime(2026, 11, 30, tzinfo=UTC)


def make_order(order_id: int, customer_id: int):
    customer = SimpleNamespace(id=customer_id, name=f"Client {customer_id}")
    return SimpleNamespace(
        id=order_id,
        created_at=NOW,
        customer_id=customer_id,
        customer=customer,
        status="delivered",
        total_cents=5999,
        items=[],
    )


class FakeRepository:
    """Customer 1 (client1@example.com) has orders 10 and 11, customer 2 has order 20."""

    def __init__(self):
        self.orders = [make_order(10, 1), make_order(11, 1), make_order(20, 2)]
        self.customers = {
            1: SimpleNamespace(id=1, name="Client 1", email="client1@example.com", user_id=None),
            2: SimpleNamespace(id=2, name="Client 2", email="client2@example.com", user_id=None),
        }
        self.listed_for: list = []

    def list_recent(self, status, customer_id, limit, before):
        self.listed_for.append(customer_id)
        return [o for o in self.orders if customer_id is None or o.customer_id == customer_id]

    def get(self, order_id):
        return next((o for o in self.orders if o.id == order_id), None)

    def saga_of(self, order_id):
        return []

    def customer_by_user_id(self, user_id):
        return next((c for c in self.customers.values() if c.user_id == user_id), None)

    def customer_by_email(self, email):
        return next((c for c in self.customers.values() if c.email == email), None)

    def link_customer(self, customer, user_id):
        customer.user_id = user_id
        return customer

    def create_customer(self, name, email, user_id):
        customer = SimpleNamespace(id=len(self.customers) + 1, name=name, email=email, user_id=user_id)
        self.customers[customer.id] = customer
        return customer


class FakeAuth:
    """GET /v1/auth/me: user 7 is client1@example.com, user 8 has never ordered."""

    profiles = {
        "7": {"email": "client1@example.com", "name": "Client 1"},
        "8": {"email": "new@example.com", "name": "Neo"},
    }

    async def me(self, user_token):
        from app.security import decode_token

        return self.profiles[decode_token(user_token).subject]


@pytest.fixture
def repo(client):
    from app.main import app
    from app.routers.orders import get_order_service
    from app.services.order_service import OrderService

    fake = FakeRepository()
    app.dependency_overrides[get_order_service] = lambda: OrderService(fake, FakeAuth())
    yield fake
    app.dependency_overrides.clear()


@pytest.fixture
def as_user():
    from app.security import create_access_token

    def make(user_id: str, *roles: str) -> dict:
        return {"Authorization": f"Bearer {create_access_token(user_id, list(roles))}"}

    return make


def test_customer_only_lists_their_own_orders(client, repo, as_user):
    r = client.get("/v1/orders?customer_id=2", headers=as_user("7", "customer"))  # asks for someone else
    assert r.status_code == 200
    assert [o["id"] for o in r.json()] == [10, 11]
    assert repo.customers[1].user_id == 7  # linked to the account on the first call


def test_staff_lists_every_order(client, repo, as_user):
    r = client.get("/v1/orders", headers=as_user("1", "analyst"))
    assert [o["id"] for o in r.json()] == [10, 11, 20]
    assert r.json()[0]["reference"] == "CMD-2026-000010"


def test_customer_reads_own_order_but_not_another(client, repo, as_user):
    assert client.get("/v1/orders/10", headers=as_user("7", "customer")).status_code == 200
    r = client.get("/v1/orders/20", headers=as_user("7", "customer"))
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden"
    assert client.get("/v1/orders/99", headers=as_user("7", "customer")).status_code == 404


def test_new_customer_has_no_orders_and_no_row_yet(client, repo, as_user):
    assert client.get("/v1/orders", headers=as_user("8", "customer")).json() == []
    assert len(repo.customers) == 2  # the row is only created when they order


def test_customer_orders_for_themself_only(client, repo, as_user):
    r = client.post("/v1/orders", json=ORDER | {"customer_id": 2}, headers=KEY | as_user("7", "customer"))
    assert r.status_code == 403
    # own order: RBAC and ownership pass, the Saga is not written yet (501)
    assert client.post("/v1/orders", json=ORDER, headers=KEY | as_user("7", "customer")).status_code == 501


def test_first_order_creates_the_customer_row(client, repo, as_user):
    client.post("/v1/orders", json=ORDER, headers=KEY | as_user("8", "customer"))
    assert repo.customer_by_user_id(8).name == "Neo"


def test_staff_must_say_which_customer(client, repo, as_user):
    r = client.post("/v1/orders", json=ORDER, headers=KEY | as_user("1", "admin"))
    assert r.status_code == 422


def test_unknown_role_is_refused(client, as_user):
    assert client.get("/v1/orders", headers=as_user("7", "client")).status_code == 403
