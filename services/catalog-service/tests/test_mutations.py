"""Écritures du catalogue (createProduct, updateProduct, archiveProduct, deleteProduct) via POST /graphql.

MongoDB est mongomock (même code de repository, en mémoire) ; les services auth, stock et commandes sont des faux qui
peuvent être coupés, donc les tests vérifient les règles : ce qui est écrit, quels appels, quel événement, ce qui se
passe
quand une dépendance est tombée.
"""

import asyncio
import json
from pathlib import Path

import httpx
import jsonschema
import mongomock
import pytest

EVENT_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[3] / "contracts" / "events" / "product_updated.json").read_text()
)
PRODUCTS = [
    {"product_id": 1, "name": "Viper", "category": "Souris gamer filaire", "price_cents": 4999, "status": "active"},
    {"product_id": 2, "name": "Orochi", "category": "Souris gamer sans fil", "price_cents": 6999, "status": "active"},
]


class Down:
    down = False

    def check(self):
        if self.down:
            raise httpx.ConnectError("service down")


class FakeAuth(Down):
    refused = False

    async def service_token(self):
        self.check()
        if self.refused:  # compte de service absent dans auth (CATALOG_SERVICE_API_KEY pas défini au moment du seed)
            request = httpx.Request("POST", "http://auth/v1/auth/token")
            raise httpx.HTTPStatusError("401", request=request, response=httpx.Response(401, request=request))
        return "svc-token"


class FakeStock(Down):
    remove_status = 204

    def __init__(self):
        self.calls, self.removed = [], []

    async def set_stock(self, product_id, warehouse_id, quantity, token):
        self.check()
        self.calls.append((product_id, warehouse_id, quantity, token))
        return httpx.Response(200, json={}, request=httpx.Request("PUT", "http://stock"))

    async def remove_product(self, product_id, token):
        self.check()
        self.removed.append((product_id, token))
        return httpx.Response(self.remove_status, request=httpx.Request("DELETE", "http://stock"))


class FakeOrders(Down):
    ordered = {1}

    async def was_ordered(self, product_id, token):
        self.check()
        assert token == "svc-token"
        return product_id in self.ordered


@pytest.fixture
def db():
    database = mongomock.MongoClient()["market"]
    database["catalog"].insert_many([dict(p) for p in PRODUCTS])
    database["counters"].insert_one({"_id": "product_id", "seq": 2})
    return database


@pytest.fixture
def fakes(db, monkeypatch):
    from app.repositories.product_repository import ProductRepository
    from app.routers import graphql
    from app.services.product_service import CatalogClients, ProductService

    clients = CatalogClients(FakeAuth(), FakeStock(), FakeOrders())
    monkeypatch.setattr(graphql, "_service", lambda: ProductService(ProductRepository(db), clients))
    return clients


@pytest.fixture
def gql(client, token):
    def call(query: str, *roles: str):
        headers = token(*roles) if roles else {}
        body = client.post("/graphql", json={"query": query}, headers=headers).json()
        if body.get("errors"):
            return None, body["errors"][0]["extensions"]["code"]
        return body["data"], None

    return call


def events(db, product_id):
    return db["catalog"].find_one({"product_id": product_id}).get("outbox", [])


CREATE = """mutation { createProduct(input: {name: " Model O ", category: "Souris gamer filaire", priceCents: 4990,
  tags: ["rgb"], attributes: {dpi_max: 19000}}) { productId name status priceCents tags attributes } }"""


def test_create_assigns_the_id_makes_stock_lines_and_queues_the_event(db, fakes, gql):
    data, err = gql(CREATE, "catalog_manager")
    assert err is None
    assert data["createProduct"] == {
        "productId": 3,
        "name": "Model O",
        "status": "active",
        "priceCents": 4990,
        "tags": ["rgb"],
        "attributes": {"dpi_max": 19000},
    }
    assert db["counters"].find_one()["seq"] == 3
    # une ligne vide dans chaque entrepôt, avec le token propre au catalogue (catalog_manager n'a pas stock:write)
    assert fakes.stock.calls == [(3, 1, 0, "svc-token"), (3, 2, 0, "svc-token"), (3, 3, 0, "svc-token")]
    [event] = events(db, 3)
    jsonschema.validate(event, EVENT_SCHEMA)
    assert event["producer"] == "catalog"
    assert event["payload"]["price_cents"] == 4990
    assert set(event["payload"]["changed_fields"]) >= {"name", "category", "price_cents", "status"}


def test_create_with_stock_down_leaves_nothing(db, fakes, gql):
    fakes.stock.down = True
    data, err = gql(CREATE, "admin")
    assert err == "DEPENDENCY_UNAVAILABLE"
    assert db["catalog"].count_documents({}) == 2  # produit retiré à nouveau (compensation)


def test_create_with_auth_down_inserts_nothing(db, fakes, gql):
    fakes.auth.down = True
    assert gql(CREATE, "admin")[1] == "DEPENDENCY_UNAVAILABLE"
    assert db["catalog"].count_documents({}) == 2
    assert db["counters"].find_one()["seq"] == 2  # aucun id utilisé


def test_create_with_the_service_account_refused_says_which_setting_to_fix(db, fakes, client, token):
    fakes.auth.refused = True
    body = client.post("/graphql", json={"query": CREATE}, headers=token("admin")).json()
    error = body["errors"][0]
    assert error["extensions"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "CATALOG_SERVICE_API_KEY" in error["message"]
    assert db["catalog"].count_documents({}) == 2


@pytest.mark.parametrize(
    "fields",
    [
        'name: "  ", category: "c", priceCents: 1',
        'name: "x", category: "c", priceCents: -1',
        'name: "x", category: "c", priceCents: 1, attributes: [1, 2]',
    ],
)
def test_create_refuses_bad_input(db, fakes, gql, fields):
    assert gql(f"mutation {{ createProduct(input: {{{fields}}}) {{ productId }} }}", "catalog_manager")[1] == (
        "BAD_USER_INPUT"
    )
    assert db["catalog"].count_documents({}) == 2
    assert fakes.stock.calls == []


def test_update_sets_only_what_changes_and_publishes_it(db, fakes, gql):
    q = 'mutation { updateProduct(productId: 2, input: {priceCents: 5999, name: "Orochi"}) { priceCents name } }'
    data, err = gql(q, "catalog_manager")
    assert data["updateProduct"] == {"priceCents": 5999, "name": "Orochi"}
    [event] = events(db, 2)
    jsonschema.validate(event, EVENT_SCHEMA)
    assert event["payload"] == {"product_id": 2, "changed_fields": ["price_cents"], "price_cents": 5999}
    gql(q, "catalog_manager")  # mêmes valeurs à nouveau : pas d'écriture, pas de deuxième événement
    assert len(events(db, 2)) == 1


def test_update_unknown_product(db, fakes, gql):
    assert gql("mutation { updateProduct(productId: 99, input: {priceCents: 1}) { productId } }", "admin")[1] == (
        "NOT_FOUND"
    )


def test_archive_hides_the_product_from_the_shop(db, fakes, gql):
    data, _ = gql("mutation { archiveProduct(productId: 2) { status } }", "catalog_manager")
    assert data["archiveProduct"]["status"] == "inactive"
    assert events(db, 2)[0]["payload"]["changed_fields"] == ["status"]
    assert gql("{ product(productId: 2) { name } }")[0]["product"] is None  # visiteur
    assert gql("{ product(productId: 2) { status } }", "catalog_manager")[0]["product"]["status"] == "inactive"


def test_delete_a_product_never_ordered(db, fakes, gql):
    data, _ = gql("mutation { deleteProduct(productId: 2) { productId deleted status } }", "catalog_manager")
    assert data["deleteProduct"] == {"productId": 2, "deleted": True, "status": "inactive"}
    assert db["catalog"].find_one({"product_id": 2}) is None
    assert fakes.stock.removed == [(2, "svc-token")]  # ses lignes de stock vides partent aussi


@pytest.mark.parametrize("status", [409, 503])
def test_delete_keeps_going_when_the_stock_lines_stay(db, fakes, gql, status):
    """Unités restantes (409) ou service stock tombé : le produit est supprimé quand même, seules des lignes à 0
    restent."""
    fakes.stock.remove_status = status
    data, err = gql("mutation { deleteProduct(productId: 2) { deleted } }", "admin")
    assert err is None and data["deleteProduct"]["deleted"] is True
    assert db["catalog"].find_one({"product_id": 2}) is None


def test_delete_an_ordered_product_keeps_its_stock_lines(db, fakes, gql):
    gql("mutation { deleteProduct(productId: 1) { deleted } }", "admin")
    assert fakes.stock.removed == []


def test_delete_an_ordered_product_archives_it(db, fakes, gql):
    data, _ = gql("mutation { deleteProduct(productId: 1) { productId deleted status } }", "catalog_manager")
    assert data["deleteProduct"] == {"productId": 1, "deleted": False, "status": "inactive"}
    assert db["catalog"].find_one({"product_id": 1})["status"] == "inactive"


def test_delete_with_orders_down_keeps_the_product(db, fakes, gql):
    fakes.orders.down = True
    assert gql("mutation { deleteProduct(productId: 2) { deleted } }", "admin")[1] == "DEPENDENCY_UNAVAILABLE"
    assert db["catalog"].find_one({"product_id": 2})["status"] == "active"


def test_logistics_cannot_write(db, fakes, gql):
    assert gql("mutation { deleteProduct(productId: 2) { deleted } }", "logistics")[1] == "FORBIDDEN"
    assert db["catalog"].count_documents({}) == 2


# ---------------------------------------------------------------------- relais : MongoDB -> Kafka


class FakeProducer:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def send(self, topic, value, key):
        if self.fail:
            raise ConnectionError("kafka down")
        self.sent.append((topic, key, json.loads(value)))
        future = asyncio.get_running_loop().create_future()
        future.set_result(None)
        return future

    async def stop(self):
        pass


def test_relay_sends_the_events_then_removes_them(db):
    from app.repositories.product_repository import ProductRepository
    from app.services.event_relay import MongoOutboxRelay
    from app.services.product_service import ProductService

    service = ProductService(ProductRepository(db))
    service.update_product(1, {"priceCents": 3999})
    service.archive_product(1)
    producer = FakeProducer()
    relay = MongoOutboxRelay(lambda: ProductRepository(db), "kafka:9092", producer=producer)
    assert asyncio.run(relay.publish_once()) == 2
    assert [(t, k, e["payload"]["changed_fields"]) for t, k, e in producer.sent] == [
        ("product_updated", b"1", ["price_cents"]),
        ("product_updated", b"1", ["status"]),
    ]
    assert "outbox" not in db["catalog"].find_one({"product_id": 1})  # le snapshot du lake garde ses champs habituels
    assert asyncio.run(relay.publish_once()) == 0


def test_relay_keeps_the_events_while_kafka_is_down(db):
    from app.repositories.product_repository import ProductRepository
    from app.services.event_relay import MongoOutboxRelay
    from app.services.product_service import ProductService

    ProductService(ProductRepository(db)).update_product(2, {"priceCents": 100})
    relay = MongoOutboxRelay(lambda: ProductRepository(db), "kafka:9092", producer=FakeProducer(fail=True))
    with pytest.raises(ConnectionError):
        asyncio.run(relay.publish_once())
    assert len(events(db, 2)) == 1
    assert ProductRepository(db).count_pending_events() == 1


def test_orders_client_asks_for_one_order_of_the_product():
    from app.clients.orders_client import OrdersClient
    from app.clients.resilience import ResilientClient

    seen = []

    def handler(request: httpx.Request):
        seen.append((str(request.url), request.headers["authorization"]))
        return httpx.Response(200, json=[{"id": 5}] if "product_id=1&" in str(request.url) else [])

    http = ResilientClient("orders", "http://orders", transport=httpx.MockTransport(handler))
    client = OrdersClient(http)
    assert asyncio.run(client.was_ordered(1, "t")) is True
    assert asyncio.run(client.was_ordered(2, "t")) is False
    assert seen[0] == ("http://orders/v1/orders?product_id=1&limit=1", "Bearer t")


def test_delete_waits_for_the_events_of_the_product(db, fakes, gql, monkeypatch):
    """Créé, modifié et supprimé en une seconde : la suppression ne doit pas perdre des événements pas encore dans
    Kafka."""
    from app.services.product_service import ProductService

    monkeypatch.setattr(ProductService, "DELETE_WAIT_S", 0.01)
    gql("mutation { updateProduct(productId: 2, input: {priceCents: 100}) { priceCents } }", "admin")
    assert gql("mutation { deleteProduct(productId: 2) { deleted } }", "admin")[1] == "DEPENDENCY_UNAVAILABLE"
    assert len(events(db, 2)) == 1  # produit et événement gardés (aucun relais n'a tourné : Kafka "tombé")
    # ce que fait le relais une fois l'envoi fait
    db["catalog"].update_one({"product_id": 2}, {"$unset": {"outbox": ""}})
    assert gql("mutation { deleteProduct(productId: 2) { deleted } }", "admin")[0]["deleteProduct"]["deleted"] is True


# ---------------------------------------------------------------------- métriques du rôle catalog_manager


def _count(mutation, outcome):
    from prometheus_client import REGISTRY

    return REGISTRY.get_sample_value("catalog_mutations_total", {"mutation": mutation, "outcome": outcome}) or 0


def test_each_mutation_counts_its_outcome(db, fakes, gql):
    before = {o: _count("updateProduct", o) for o in ("ok", "4xx", "5xx")}
    gql("mutation { updateProduct(productId: 2, input: {priceCents: 5999}) { priceCents } }", "catalog_manager")
    gql("mutation { updateProduct(productId: 99, input: {priceCents: 1}) { productId } }", "admin")  # NOT_FOUND
    gql("mutation { updateProduct(productId: 2, input: {priceCents: 1}) { productId } }", "logistics")  # FORBIDDEN
    assert {o: _count("updateProduct", o) - before[o] for o in before} == {"ok": 1, "4xx": 2, "5xx": 0}


def test_a_dependency_down_counts_as_5xx(db, fakes, gql):
    before = _count("deleteProduct", "5xx")
    fakes.orders.down = True
    gql("mutation { deleteProduct(productId: 2) { deleted } }", "admin")
    assert _count("deleteProduct", "5xx") - before == 1


def test_relay_measures_the_delay_from_the_change_to_kafka(db):
    from prometheus_client import REGISTRY

    from app.repositories.product_repository import ProductRepository
    from app.services.event_relay import MongoOutboxRelay
    from app.services.product_service import ProductService

    count = REGISTRY.get_sample_value("catalog_product_event_delay_seconds_count") or 0
    ProductService(ProductRepository(db)).update_product(2, {"priceCents": 4242})
    relay = MongoOutboxRelay(lambda: ProductRepository(db), "kafka:9092", producer=FakeProducer())
    assert asyncio.run(relay.publish_once()) == 1
    assert REGISTRY.get_sample_value("catalog_product_event_delay_seconds_count") == count + 1
    assert REGISTRY.get_sample_value("catalog_product_event_delay_seconds_bucket", {"le": "60.0"}) == count + 1


def test_relay_ignores_an_event_without_a_date():
    from datetime import UTC, datetime

    from prometheus_client import REGISTRY

    from app.services.event_relay import observe_delay

    count = REGISTRY.get_sample_value("catalog_product_event_delay_seconds_count") or 0
    observe_delay({"event_id": "x"}, datetime.now(UTC))
    observe_delay({"occurred_at": "not a date"}, datetime.now(UTC))
    assert (REGISTRY.get_sample_value("catalog_product_event_delay_seconds_count") or 0) == count
