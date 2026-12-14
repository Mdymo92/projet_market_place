"""Business logic of the catalog: reads, and the writes of the catalog manager.

create  = check, product_id from the counter, insert, then an empty stock line in each warehouse
          (PUT /v1/inventory/{id} on the stock service). Stock service down: the product is removed again,
          so a retry never leaves a half-made product (DEPENDENCY_UNAVAILABLE, nothing created).
update  = $set the fields that really change + a product_updated event, in one atomic MongoDB update
          (the lake keeps the price history from these events)
archive = update to status inactive: hidden from the shop, kept in past orders
delete  = ask the orders service if the product was ever ordered: yes -> archive, no -> delete, once the
          relay has sent the product's last events (they live in the document, a delete would lose them)

Calls to the stock and orders services use the catalog's own service_account token: the catalog_manager
role may edit products, not stock or orders (docs/rbac.md).
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache

import httpx

from app.clients.auth_client import AuthClient
from app.clients.orders_client import OrdersClient
from app.clients.resilience import CircuitOpen, RetryableStatus
from app.clients.stock_client import StockClient
from app.core.config import get_settings
from app.core.events import new_event
from app.exceptions import DependencyUnavailable, InvalidRequest, NotFound
from app.repositories.product_repository import ProductRepository
from app.schemas.product import to_graphql, to_mongo_fields, to_mongo_filter

log = logging.getLogger("catalog")
DOWN = (CircuitOpen, RetryableStatus, httpx.HTTPError)  # a dependency that is down, too slow or refusing


@dataclass
class CatalogClients:
    auth: AuthClient
    stock: StockClient
    orders: OrdersClient


@lru_cache
def default_clients() -> CatalogClients:
    """One set per process: the circuit breakers and the cached service token must be shared."""
    return CatalogClients(AuthClient(), StockClient(), OrdersClient())


class StockTotals:
    """Total units per product, summed from the stock lines of the inventory service.

    One call for the whole catalog, kept TTL_S seconds and shared by every request of the process, so a page
    of 20 products (or a burst of visitors) costs at most one call. The inventory service down or refusing:
    None, the catalog still answers (the stock is shown as unknown), and the next try waits RETRY_S seconds.
    """

    TTL_S, RETRY_S = 5.0, 15.0

    def __init__(self, clients_factory=None, clock=time.monotonic):
        self._clients_factory = clients_factory or default_clients
        self._clock = clock
        self._totals: dict[int, int] | None = None
        self._until = 0.0
        self._lock = asyncio.Lock()

    async def of(self, product_id: int) -> int | None:
        totals = await self._current()
        return None if totals is None else totals.get(product_id, 0)

    async def _current(self) -> dict[int, int] | None:
        if self._clock() < self._until:
            return self._totals
        async with self._lock:  # the 20 products of a page resolve together: only the first one calls
            if self._clock() < self._until:
                return self._totals
            clients = self._clients_factory()
            try:
                lines = await clients.stock.stock_lines(await clients.auth.service_token())
                totals: dict[int, int] = {}
                for line in lines:
                    totals[line["product_id"]] = totals.get(line["product_id"], 0) + line["quantity"]
                self._totals, self._until = totals, self._clock() + self.TTL_S
            except DOWN as exc:
                log.warning("stock totals unavailable (%s), shown as unknown for %.0f s", exc, self.RETRY_S)
                self._totals, self._until = None, self._clock() + self.RETRY_S
            return self._totals


@lru_cache
def stock_totals() -> StockTotals:
    return StockTotals()


def validate(fields: dict) -> None:
    """Rules the GraphQL types cannot say. Raises InvalidRequest (BAD_USER_INPUT)."""
    if "name" in fields and not fields["name"]:
        raise InvalidRequest("name must not be empty")
    if "category" in fields and not fields["category"]:
        raise InvalidRequest("category must not be empty")
    if "price_cents" in fields and fields["price_cents"] < 0:
        raise InvalidRequest("priceCents must be >= 0 (integer cents)")
    if "attributes" in fields and not isinstance(fields["attributes"], dict):
        raise InvalidRequest("attributes must be a JSON object")


def product_updated(product_id: int, changed: list[str], price_cents: int) -> dict:
    """contracts/events/product_updated.json; the current price always travels, for the lake price history."""
    payload = {"product_id": product_id, "changed_fields": sorted(changed), "price_cents": price_cents}
    return new_event("product_updated", "catalog", payload)


class ProductService:
    # a delete waits for the relay to send the product's last events (it runs every 0.5 s): 6 x 0.5 s
    DELETE_TRIES, DELETE_WAIT_S = 6, 0.5

    def __init__(self, repository: ProductRepository, clients: CatalogClients | None = None):
        self.repository = repository
        self._clients = clients

    @property
    def clients(self) -> CatalogClients:
        if self._clients is None:  # built on the first write only: reads never need them
            self._clients = default_clients()
        return self._clients

    # ------------------------------------------------------------------ reads
    def list_products(self, filter: dict | None, limit: int, offset: int, active_only: bool = False) -> dict:
        query = to_mongo_filter(filter)
        if active_only:  # shop view: an archived product is not for sale
            query["status"] = "active"
        docs = self.repository.find(query, min(limit, 100), offset)
        return {"items": [to_graphql(d) for d in docs], "total": self.repository.count(query)}

    def get_product(self, product_id: int, active_only: bool = False) -> dict | None:
        doc = self.repository.get(product_id)
        if not doc or (active_only and doc["status"] != "active"):
            return None
        return to_graphql(doc)

    def categories(self) -> list[str]:
        return self.repository.categories()

    # ------------------------------------------------------------------ writes
    async def service_token(self) -> str:
        try:
            return await self.clients.auth.service_token()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):  # auth is up but does not know this service account
                raise DependencyUnavailable(
                    "the auth service refused the catalog-service account: set CATALOG_SERVICE_API_KEY in .env, "
                    "recreate auth-service and catalog-service, then run make seed"
                ) from exc
            raise DependencyUnavailable("auth service unavailable, retry later") from exc
        except DOWN as exc:
            raise DependencyUnavailable("auth service unavailable, retry later") from exc

    async def create_product(self, data: dict) -> dict:
        fields = to_mongo_fields(data)
        fields.setdefault("status", "active")
        fields.setdefault("tags", [])
        validate(fields)
        token = await self.service_token()  # before the insert: auth down = nothing created
        product_id = self.repository.next_product_id()
        doc = {"product_id": product_id, **fields, "indexed_at": datetime.now(UTC)}
        self.repository.insert(doc)
        try:
            for warehouse_id in get_settings().new_product_warehouse_ids:
                resp = await self.clients.stock.set_stock(product_id, warehouse_id, 0, token)
                resp.raise_for_status()
        except DOWN as exc:  # compensation: no product without its stock lines
            self.repository.delete(product_id)
            log.warning("create product %s: stock service failed (%s), product removed", product_id, exc)
            raise DependencyUnavailable("stock service unavailable, product not created, retry later") from exc
        # the event only once the product is complete (a removed product never reaches the lake)
        created = self.repository.update(product_id, {}, product_updated(product_id, list(fields), doc["price_cents"]))
        log.info("product %s created", product_id, extra={"product_id": product_id})
        return to_graphql(created)

    def update_product(self, product_id: int, data: dict) -> dict:
        doc = self.repository.get(product_id)
        if not doc:
            raise NotFound(f"product {product_id} not found")
        fields = to_mongo_fields(data)
        validate(fields)
        changed = {k: v for k, v in fields.items() if doc.get(k) != v}
        if not changed:  # nothing new: no write, no event
            return to_graphql(doc)
        price = changed.get("price_cents", doc["price_cents"])
        event = product_updated(product_id, list(changed), price)
        updated = self.repository.update(product_id, {**changed, "indexed_at": datetime.now(UTC)}, event)
        if updated is None:  # deleted in between
            raise NotFound(f"product {product_id} not found")
        log.info("product %s updated: %s", product_id, ",".join(sorted(changed)), extra={"product_id": product_id})
        return to_graphql(updated)

    def archive_product(self, product_id: int) -> dict:
        return self.update_product(product_id, {"status": "inactive"})

    async def delete_product(self, product_id: int) -> dict:
        if not self.repository.get(product_id):
            raise NotFound(f"product {product_id} not found")
        token = await self.service_token()
        try:
            ordered = await self.clients.orders.was_ordered(product_id, token)
        except DOWN as exc:  # never delete blindly: an ordered product must stay readable
            raise DependencyUnavailable("orders service unavailable, product kept, retry later") from exc
        if ordered:
            archived = self.archive_product(product_id)
            return {"productId": product_id, "deleted": False, "status": archived["status"]}
        for _ in range(self.DELETE_TRIES):
            if self.repository.delete_if_sent(product_id):
                break
            if not self.repository.get(product_id):
                raise NotFound(f"product {product_id} not found")
            await asyncio.sleep(self.DELETE_WAIT_S)  # its events are still in the document
        else:  # Kafka down: deleting now would lose the events of the product
            raise DependencyUnavailable("events of this product not yet sent to Kafka, product kept, retry later")
        log.info("product %s deleted (never ordered)", product_id, extra={"product_id": product_id})
        # its empty stock lines go too, else they stay in the low stock list without a name. The product is
        # already gone: a refusal or a stock service down only leaves lines at 0, so it is logged, not raised
        try:
            resp = await self.clients.stock.remove_product(product_id, token)
            resp.raise_for_status()
        except DOWN as exc:
            log.warning("product %s deleted but its stock lines were kept: %s", product_id, exc)
        return {"productId": product_id, "deleted": True, "status": "inactive"}
