"""Product.stock: total units per product, from the inventory service, one call for a whole page.

The stock and auth services are fakes; the clock is a fake too, so the 5 s cache is checked without waiting.
"""

import asyncio

import httpx
import mongomock
import pytest

from app.services.product_service import CatalogClients, StockTotals

LINES = [
    {"product_id": 1, "warehouse_id": 1, "quantity": 10},
    {"product_id": 1, "warehouse_id": 2, "quantity": 5},
    {"product_id": 2, "warehouse_id": 3, "quantity": 0},
]


class FakeAuth:
    async def service_token(self):
        return "svc-token"


class FakeStock:
    def __init__(self):
        self.calls = 0
        self.down = False

    async def stock_lines(self, token):
        assert token == "svc-token"  # the catalog's own account, never the visitor's token
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("stock service down")
        await asyncio.sleep(0)  # let the other resolvers of the page run meanwhile
        return LINES


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def stock():
    return FakeStock()


@pytest.fixture
def totals(stock):
    return StockTotals(lambda: CatalogClients(FakeAuth(), stock, None), clock=Clock())


def run(coro):
    return asyncio.run(coro)


def test_sums_every_warehouse_and_unknown_product_is_zero(totals):
    async def page():
        return [await totals.of(1), await totals.of(2), await totals.of(3)]

    assert run(page()) == [15, 0, 0]


def test_a_page_of_products_costs_one_call_then_the_cache_holds_5_s(totals, stock):
    async def page():
        return await asyncio.gather(*(totals.of(pid) for pid in (1, 2, 1, 2)))

    assert run(page()) == [15, 0, 15, 0]
    assert stock.calls == 1
    totals._clock.now += 4
    run(totals.of(1))
    assert stock.calls == 1
    totals._clock.now += 2  # past 5 s: asked again
    run(totals.of(1))
    assert stock.calls == 2


def test_stock_service_down_gives_null_and_waits_before_asking_again(totals, stock):
    stock.down = True
    assert run(totals.of(1)) is None
    totals._clock.now += 10
    assert run(totals.of(1)) is None
    assert stock.calls == 1  # not hammered while it is down
    stock.down = False
    totals._clock.now += 6  # 16 s after the failure
    assert run(totals.of(1)) == 15


def test_graphql_products_show_the_stock(client, monkeypatch, totals):
    from app.repositories.product_repository import ProductRepository
    from app.routers import graphql
    from app.services.product_service import ProductService

    db = mongomock.MongoClient()["market"]
    db["catalog"].insert_many(
        [
            {"product_id": 1, "name": "Viper", "category": "Souris", "price_cents": 4999, "status": "active"},
            {"product_id": 2, "name": "Orochi", "category": "Souris", "price_cents": 6999, "status": "active"},
        ]
    )
    monkeypatch.setattr(graphql, "_service", lambda: ProductService(ProductRepository(db)))
    monkeypatch.setattr(graphql, "stock_totals", lambda: totals)
    body = client.post("/graphql", json={"query": "{ products { items { productId stock } } }"}).json()
    assert body["data"]["products"]["items"] == [{"productId": 1, "stock": 15}, {"productId": 2, "stock": 0}]
