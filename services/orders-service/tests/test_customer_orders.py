"""Teacher's note on authentication: a customer only reads and creates their own orders.

The database and the auth service are replaced by fakes, so these tests check the rule itself.
"""

import pytest

from tests.fakes import FakeAuth, FakeCatalog, FakePayment, FakeRepository, FakeStock

ORDER = {"items": [{"product_id": 1, "quantity": 1}]}
KEY = {"Idempotency-Key": "test-key-0002"}


@pytest.fixture
def repo(client):
    from app.main import app
    from app.routers.orders import get_order_service
    from app.services.order_service import OrderService, SagaClients

    fake = FakeRepository()
    clients = SagaClients(FakeAuth(), FakeCatalog(), FakeStock(), FakePayment())
    app.dependency_overrides[get_order_service] = lambda: OrderService(fake, clients=clients)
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
    assert repo.released == 1  # the connection goes back to the pool before the answer is sent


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
    # own order: RBAC and ownership pass, the Saga runs for customer 1 (found from the token)
    r = client.post("/v1/orders", json=ORDER, headers=KEY | as_user("7", "customer"))
    assert (r.status_code, r.json()["customer_id"], r.json()["status"]) == (201, 1, "paid")


def test_first_order_creates_the_customer_row(client, repo, as_user):
    client.post("/v1/orders", json=ORDER, headers=KEY | as_user("8", "customer"))
    assert repo.customer_by_user_id(8).name == "Neo"


def test_staff_must_say_which_customer(client, repo, as_user):
    r = client.post("/v1/orders", json=ORDER, headers=KEY | as_user("1", "admin"))
    assert r.status_code == 422


def test_unknown_role_is_refused(client, as_user):
    assert client.get("/v1/orders", headers=as_user("7", "client")).status_code == 403


def test_filter_by_product_for_the_catalog(client, repo, as_user):
    """The catalog service asks "was product 3 ever ordered?" before deleting it (service account token)."""
    svc = as_user("svc:catalog-service", "service_account")
    assert [o["id"] for o in client.get("/v1/orders?product_id=3&limit=1", headers=svc).json()] == [20]
    assert client.get("/v1/orders?product_id=150&limit=1", headers=svc).json() == []
