"""GraphQL contract and security, without MongoDB (the checks happen before any query)."""


def test_schema_follows_the_contract():
    from app.routers.graphql import schema

    assert {"products", "product", "categories"} <= set(schema.query_type.fields)
    for name in ("createProduct", "updateProduct", "archiveProduct", "deleteProduct"):
        assert name in schema.mutation_type.fields


def test_graphql_requires_a_token(client):
    query = {"query": "{ categories }"}
    assert client.post("/graphql", json=query).status_code == 401  # no redirect to /graphql/
    assert client.post("/graphql", json=query, headers={"Authorization": "Bearer nope"}).status_code == 401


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
