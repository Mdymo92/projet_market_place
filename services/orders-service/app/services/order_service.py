"""Business logic of the orders service.

Who sees what (teacher's note on authentication):
  - staff and service accounts (orders:read) see every order;
  - a customer (orders:read_own) only sees their own orders, and orders for themself only.
    The customer is found from the token (sub = auth user id), never from the request.

Saga for POST /v1/orders, orchestrated here. Every step is written to orders.saga_log (GET /v1/orders/{id}),
is a span of the trace in Jaeger, and every status change publishes an order event (outbox, topic orders):
  0. same Idempotency-Key already used -> that order (200); if its Saga had stopped half way, it is resumed
  1. catalog: current price of each product (unknown or inactive product -> 422, nothing written)
  2. order (pending) + lines + key + order_created, in ONE transaction
  3. stock: reserve                    (Idempotency-Key = f"{key}:reserve")   409 -> order cancelled, 409
  4. payment: pay                      (Idempotency-Key = f"{key}:pay")
       refused -> stock: release (compensation), status payment_failed
  5. stock: commit, status paid
A dependency down (timeout, circuit breaker open) after step 2 -> 503, and the order stays pending with the
failed step in its trace. It is not lost: the same POST again, or the recovery task (recover_stuck_orders,
every few seconds), resumes it. Every call is idempotent, so a resumed Saga never reserves or charges twice,
and finish() only moves a pending order, so the final status and its event are written once.
"""

import logging
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache

import httpx

from app.clients.auth_client import AuthClient
from app.clients.catalog_client import CatalogClient
from app.clients.payment_client import PaymentClient
from app.clients.resilience import CircuitOpen, RetryableStatus
from app.clients.stock_client import StockClient
from app.core.events import new_event
from app.exceptions import Conflict, DependencyUnavailable, Forbidden, InvalidRequest, NotFound
from app.models import Customer, Order
from app.repositories.order_repository import OrderRepository
from app.schemas.order import OrderCreate, OrderDetail, OrderItemOut, OrderOut, SagaStepOut
from app.security import Principal

log = logging.getLogger("saga")
DOWN = (CircuitOpen, RetryableStatus, httpx.HTTPError)  # what a dependency that is down or too slow raises
EVENT_OF_STATUS = {
    "pending": "order_created",
    "paid": "order_paid",
    "payment_failed": "order_payment_failed",
    "cancelled": "order_cancelled",
}

try:
    from opentelemetry import trace

    tracer = trace.get_tracer("saga")
except ImportError:  # pragma: no cover - tracing is optional in unit tests
    tracer = None


@contextmanager
def span(step: str, order_id: int):
    """One span per Saga step, inside the trace of the request (the HTTP calls are child spans)."""
    if tracer is None:
        yield
        return
    with tracer.start_as_current_span(f"saga {step}") as current:
        current.set_attribute("order.id", order_id)
        yield


class SagaClients:
    """The four dependencies of the Saga. One instance per process: the circuit breakers and the service
    token must outlive a request (a breaker that forgets its failures never opens)."""

    def __init__(self, auth=None, catalog=None, stock=None, payment=None):
        self.auth = auth or AuthClient()
        self.catalog = catalog or CatalogClient()
        self.stock = stock or StockClient()
        self.payment = payment or PaymentClient()


@lru_cache
def default_clients() -> SagaClients:
    return SagaClients()


def order_event(order: Order) -> dict:
    payload = {
        "order_id": order.id,
        "customer_id": order.customer_id,
        "status": order.status,
        "total_cents": order.total_cents,
        "items": [
            {"product_id": i.product_id, "quantity": i.quantity, "unit_price_cents": i.unit_price_cents}
            for i in order.items
        ],
    }
    return new_event(EVENT_OF_STATUS[order.status], "orders", payload)


def reference(order: Order) -> str:
    return f"CMD-{order.created_at:%Y}-{order.id:06d}"


def to_out(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id,
        reference=reference(order),
        customer_id=order.customer_id,
        customer_name=order.customer.name if order.customer else None,
        status=order.status,
        total_cents=order.total_cents,
        created_at=order.created_at,
    )


class OrderService:
    def __init__(self, repository: OrderRepository, auth=None, clients: SagaClients | None = None):
        self.repository = repository
        self._auth = auth
        self._clients = clients

    @property
    def clients(self) -> SagaClients:
        if self._clients is None:
            self._clients = default_clients()
        return self._clients

    @property
    def auth(self) -> AuthClient:
        return self._auth or self.clients.auth

    @staticmethod
    def sees_all(principal: Principal) -> bool:
        return principal.can("orders:read")

    async def customer_of(self, principal: Principal, create: bool = False) -> Customer | None:
        """The customer row of a logged-in customer, linked on their first call.

        1. already linked: customers.user_id = sub
        2. else ask the auth service who the caller is (their own token) and match on email
        3. else create the row, only when they place an order (create=True)
        """
        user_id = int(principal.subject)
        customer = self.repository.customer_by_user_id(user_id)
        if customer:
            return customer
        self.repository.release_connection()
        try:
            profile = await self.auth.me(principal.token)
        except (CircuitOpen, httpx.HTTPError) as exc:
            raise DependencyUnavailable("auth service unavailable, retry later") from exc
        customer = self.repository.customer_by_email(profile["email"])
        if customer:
            return self.repository.link_customer(customer, user_id)
        if create:
            name = profile.get("name") or profile["email"].split("@")[0]
            return self.repository.create_customer(name, profile["email"], user_id)
        return None

    async def list_orders(
        self,
        principal: Principal,
        status: str | None,
        customer_id: int | None,
        limit: int,
        before: datetime | None,
        product_id: int | None = None,
    ) -> list[OrderOut]:
        if not self.sees_all(principal):
            customer = await self.customer_of(principal)
            if customer is None:
                return []  # logged in but never ordered
            customer_id = customer.id  # whatever was asked, a customer only gets their own orders
        orders = [to_out(o) for o in self.repository.list_recent(status, customer_id, limit, before, product_id)]
        self.repository.release_connection()  # before the answer is sent, see release_connection()
        return orders

    async def get_order(self, principal: Principal, order_id: int) -> OrderDetail:
        order = self.repository.get(order_id)
        if order is None:
            raise NotFound("order not found")
        if not self.sees_all(principal):
            customer = await self.customer_of(principal)
            if customer is None or order.customer_id != customer.id:
                raise Forbidden("this order belongs to another customer")
        detail = OrderDetail(
            **to_out(order).model_dump(),
            items=[OrderItemOut.model_validate(i, from_attributes=True) for i in order.items],
            saga=[SagaStepOut.model_validate(s, from_attributes=True) for s in self.repository.saga_of(order.id)],
        )
        self.repository.release_connection()
        return detail

    # ---------------------------------------------------------------- Saga
    async def place_order(
        self, principal: Principal, order: OrderCreate, idempotency_key: str
    ) -> tuple[OrderOut, bool]:
        """Returns (order, created). created=False: the key was already used (HTTP 200)."""
        if self.sees_all(principal):
            if order.customer_id is None:
                raise InvalidRequest("customer_id is required")
            customer_id = order.customer_id
        else:
            customer = await self.customer_of(principal, create=True)
            if order.customer_id is not None and order.customer_id != customer.id:
                raise Forbidden("a customer can only order for themself")
            customer_id = customer.id

        existing = self.repository.find_by_idempotency_key(idempotency_key)
        if existing is None:
            lines = await self.priced_lines(order)  # step 1, before anything is written
            existing = self.repository.create_order(customer_id, lines, idempotency_key, order_event)  # step 2
            created = existing is not None
            if not created:  # same key sent twice at the same time: the other request created it
                existing = self.repository.find_by_idempotency_key(idempotency_key)
        else:
            created = False
        if existing.customer_id != customer_id:
            raise Conflict("this Idempotency-Key was already used for another order")
        if existing.status == "pending":
            await self.run_saga(existing, idempotency_key)
        if existing.status == "cancelled" and created:
            raise Conflict(f"not enough stock, order {reference(existing)} cancelled")
        out = to_out(existing)
        self.repository.release_connection()
        return out, created

    async def service_token(self) -> str:
        self.repository.release_connection()
        try:
            return await self.clients.auth.service_token()
        except DOWN as exc:
            raise DependencyUnavailable("auth service unavailable, retry later") from exc

    async def priced_lines(self, order: OrderCreate) -> list[tuple[int, int, int]]:
        """Step 1: the price comes from the catalog, never from the client."""
        token = await self.service_token()
        quantities: dict[int, int] = {}
        for item in order.items:
            quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity
        lines = []
        for product_id, quantity in quantities.items():
            try:
                product = await self.clients.catalog.product(product_id, token)
            except DOWN as exc:
                raise DependencyUnavailable("catalog service unavailable, retry later") from exc
            if not product or product.get("status") != "active":
                raise InvalidRequest(f"product {product_id} is unknown or no longer sold")
            lines.append((product_id, quantity, int(product["priceCents"])))
        return lines

    def _down(self, order: Order, step: str, service: str, exc: Exception):
        detail = f"{service} service unavailable ({type(exc).__name__}), the Saga will be resumed"
        trace = self.repository.saga_of(order.id)
        if not trace or (trace[-1].step, trace[-1].outcome, trace[-1].detail) != (step, "failed", detail):
            self.repository.log_step(order.id, step, "failed", detail)  # once per outage, not once per retry
        log.warning("saga order %s: %s", order.id, detail, extra={"order_id": order.id})
        return DependencyUnavailable(
            f"{service} service unavailable, order {reference(order)} kept pending, retry later"
        )

    async def run_saga(self, order: Order, key: str) -> Order:
        """Steps 3 to 5. Safe to run again on the same order: every call is idempotent."""
        items = [{"product_id": i.product_id, "quantity": i.quantity} for i in order.items]
        trace = {(s.step, s.outcome, s.detail) for s in self.repository.saga_of(order.id)}
        done = {(step, outcome) for step, outcome, _ in trace}  # a resumed Saga skips what is already done
        token = await self.service_token()  # also gives the database connection back before the calls

        if ("reserve_stock", "ok") not in done:
            with span("reserve_stock", order.id):  # step 3
                try:
                    resp = await self.clients.stock.reserve(order.id, items, f"{key}:reserve", token)
                    if resp.status_code != 409:
                        resp.raise_for_status()
                except DOWN as exc:
                    raise self._down(order, "reserve_stock", "stock", exc) from exc
            if resp.status_code == 409:
                detail = resp.json().get("detail", "not enough stock")
                self.repository.finish(order, "cancelled", [("reserve_stock", "failed", detail)], order_event)
                return order
            replay = " (already reserved, replayed)" if resp.status_code == 200 else ""
            lines = ", ".join(
                f"{r['quantity']} x product {r['product_id']} in warehouse {r['warehouse_id']}" for r in resp.json()
            )
            self.repository.log_step(order.id, "reserve_stock", "ok", lines + replay)

        if ("pay", "ok") not in done:
            with span("pay", order.id):  # step 4
                try:
                    resp = await self.clients.payment.pay(order.id, order.total_cents, f"{key}:pay", token)
                    resp.raise_for_status()
                except DOWN as exc:
                    raise self._down(order, "pay", "payment", exc) from exc
            payment = resp.json()
            if payment["status"] != "succeeded":
                refusal = f"payment {payment['id']} refused: {payment.get('failure_reason')}"
                if ("pay", "failed", refusal) not in trace:
                    self.repository.log_step(order.id, "pay", "failed", refusal)
                with span("release_stock", order.id):  # compensation
                    try:
                        (await self.clients.stock.release(order.id, token)).raise_for_status()
                    except DOWN as exc:
                        raise self._down(order, "release_stock", "stock", exc) from exc
                steps = [("release_stock", "compensated", "reserved stock put back")]
                self.repository.finish(order, "payment_failed", steps, order_event)
                return order
            self.repository.log_step(order.id, "pay", "ok", f"payment {payment['id']}: {order.total_cents} cents")

        with span("confirm", order.id):  # step 5
            try:
                (await self.clients.stock.commit(order.id, token)).raise_for_status()
            except DOWN as exc:
                raise self._down(order, "confirm", "stock", exc) from exc
        self.repository.finish(order, "paid", [("confirm", "ok", "stock committed, order paid")], order_event)
        return order


async def recover_stuck_orders(repository: OrderRepository, clients: SagaClients, older_than_s: int) -> int:
    """Resume the Sagas that stopped half way (status pending for more than older_than_s). Returns how many ended."""
    service = OrderService(repository, clients=clients)
    ended = 0
    for order, key in repository.stuck_orders(older_than_s):
        try:
            await service.run_saga(order, key)
        except DependencyUnavailable as exc:
            log.info("saga recovery: order %s still waiting (%s)", order.id, exc.detail)
            break  # the dependency is still down: try again at the next round
        ended += order.status != "pending"
        log.info("saga recovery: order %s resumed, now %s", order.id, order.status, extra={"order_id": order.id})
    return ended
