"""Contrat GraphQL et sécurité, sans MongoDB (les vérifications ont lieu avant toute requête)."""


def test_schema_follows_the_contract():
    from app.routers.graphql import schema

    assert {"products", "product", "categories"} <= set(schema.query_type.fields)
    for name in ("createProduct", "updateProduct", "archiveProduct", "deleteProduct"):
        assert name in schema.mutation_type.fields


def test_a_sent_token_must_be_valid(client, token):
    query = {"query": "{ categories }"}
    assert client.post("/graphql", json=query, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/graphql", json=query, headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.post("/graphql", json=query, headers=token("customer", ttl_minutes=-1)).status_code == 401


def test_visitor_without_token_cannot_write(client):
    r = client.post("/graphql", json={"query": "mutation { archiveProduct(productId: 1) { productId } }"})
    assert r.status_code == 200  # pas de redirection vers /graphql/, GraphQL répond avec une erreur
    assert r.json()["errors"][0]["extensions"]["code"] == "FORBIDDEN"


def test_customer_cannot_write(client, token):
    r = client.post(
        "/graphql", json={"query": "mutation { archiveProduct(productId: 1) { productId } }"}, headers=token("customer")
    )
    assert r.json()["errors"][0]["extensions"]["code"] == "FORBIDDEN"


def test_shop_view_hides_archived_products():
    from app.services.product_service import ProductService

    class Repo:
        docs = {1: {"product_id": 1, "name": "a", "category": "c", "price_cents": 1, "status": "inactive"}}
        queries: list = []

        def find(self, query, limit, offset):
            self.queries.append(query)
            return []

        def count(self, query):
            return 0

        def get(self, product_id):
            return self.docs.get(product_id)

    service = ProductService(Repo())
    service.list_products({"status": "inactive"}, 10, 0, active_only=True)
    assert Repo.queries[-1]["status"] == "active"
    assert service.get_product(1, active_only=True) is None
    assert service.get_product(1)["status"] == "inactive"


def test_analyst_cannot_write(client, token):
    r = client.post(
        "/graphql", json={"query": "mutation { archiveProduct(productId: 1) { productId } }"}, headers=token("analyst")
    )
    assert r.json()["errors"][0]["extensions"]["code"] == "FORBIDDEN"


def test_mongo_filter():
    from app.schemas.product import to_mongo_filter

    assert to_mongo_filter({"category": "Souris gamer sans fil", "maxPriceCents": 5000, "search": "viper"}) == {
        "category": "Souris gamer sans fil",
        "price_cents": {"$lte": 5000},
        "$text": {"$search": "viper"},
    }


def test_dates_are_sent_with_their_utc_offset():
    # MongoDB renvoie des datetimes UTC naïfs : sans +00:00 l'application web les affichait en heure française (1 h
    # trop tôt)
    from datetime import UTC, datetime, timedelta, timezone

    from app.routers.graphql import _serialize_dt

    assert _serialize_dt(datetime(2026, 12, 15, 10, 5)) == "2026-12-15T10:05:00+00:00"
    paris = timezone(timedelta(hours=1))
    assert _serialize_dt(datetime(2026, 12, 15, 11, 5, tzinfo=paris)) == "2026-12-15T11:05:00+01:00"
    assert _serialize_dt(datetime(2026, 12, 15, 10, 5, tzinfo=UTC)).endswith("+00:00")
