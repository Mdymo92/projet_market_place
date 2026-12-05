"""Depth limit: a query nested too deep is refused before any resolver runs."""

from graphql import build_schema, parse, validate

from app.routers.depth_limit import depth_limit

# a recursive type, so a query can be as deep as we want (the catalog schema is flat)
TREE = build_schema("type Query { node: Node } type Node { child: Node, id: Int }")


def nested(levels: int) -> str:
    return "{ " + "node { " + "child { " * (levels - 2) + "id" + " }" * (levels - 1) + " }"


def errors(query: str, max_depth: int = 5):
    return validate(TREE, parse(query), [depth_limit(max_depth)])


def test_query_at_the_limit_passes():
    assert errors(nested(5)) == []


def test_query_above_the_limit_is_refused():
    [error] = errors(nested(6))
    assert error.extensions["code"] == "BAD_USER_INPUT"
    assert "depth 6" in error.message


def test_fragments_count_in_the_depth():
    query = "{ node { ...deep } } fragment deep on Node { child { child { child { child { id } } } } }"
    assert len(errors(query)) == 1


def test_introspection_is_not_counted():
    assert errors("{ __schema { types { fields { type { ofType { name } } } } } }") == []


def test_the_screens_queries_pass_on_the_real_schema():
    from app.routers.graphql import schema

    query = "{ products(limit: 5) { total items { productId name priceCents stock attributes } } categories }"
    assert validate(schema, parse(query), [depth_limit()]) == []


def test_the_endpoint_refuses_a_deep_query(client):
    # unknown fields also fail, but the depth error must be among the errors, before any resolver
    deep = "{ products { items { a { b { c { d } } } } } }"
    response = client.post("/graphql", json={"query": deep})
    codes = [e.get("extensions", {}).get("code") for e in response.json()["errors"]]
    assert "BAD_USER_INPUT" in codes
