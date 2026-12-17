"""Les quatre cas que le jury vérifie : 401 sans token, 401 expiré, 403 mauvais rôle, OK bon rôle."""

ORDER = {"customer_id": 1, "items": [{"product_id": 1, "quantity": 1}]}
KEY = {"Idempotency-Key": "test-key-0001"}


def test_no_token_is_401(client):
    r = client.post("/v1/orders", json=ORDER, headers=KEY)
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


def test_expired_token_is_401(client, token):
    r = client.post("/v1/orders", json=ORDER, headers=KEY | token("admin", ttl_minutes=-1))
    assert r.status_code == 401
    assert r.json()["detail"] == "token expired"


def test_bad_signature_is_401(client):
    assert client.get("/v1/orders", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401


def test_analyst_cannot_create_order(client, token):
    r = client.post("/v1/orders", json=ORDER, headers=KEY | token("analyst"))
    assert r.status_code == 403
    assert r.json()["code"] == "forbidden"


def test_service_account_passes_rbac(client, token):
    # authentification et RBAC passent, le Saga tourne (base et services remplacés par des faux)
    from app.main import app
    from app.routers.orders import get_order_service
    from app.services.order_service import OrderService, SagaClients
    from tests.fakes import FakeAuth, FakeCatalog, FakePayment, FakeRepository, FakeStock

    clients = SagaClients(FakeAuth(), FakeCatalog(), FakeStock(), FakePayment())
    app.dependency_overrides[get_order_service] = lambda: OrderService(FakeRepository(), clients=clients)
    try:
        r = client.post("/v1/orders", json=ORDER | {"customer_id": 1}, headers=KEY | token("service_account"))
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 201


def test_idempotency_key_required(client, token):
    assert client.post("/v1/orders", json=ORDER, headers=token("admin")).status_code == 422


def test_errors_carry_the_request_id(client):
    r = client.get("/v1/orders", headers={"X-Request-ID": "abc-123"})
    assert r.json()["request_id"] == "abc-123"
