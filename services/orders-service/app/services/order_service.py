"""Logique métier du service commandes.

Qui voit quoi (note de l'enseignant sur l'authentification) :
  - le personnel et les comptes de service (orders:read) voient toutes les commandes ;
  - un client (orders:read_own) ne voit que ses propres commandes, et ne commande que pour lui-même.
    Le client est trouvé à partir du token (sub = id utilisateur auth), jamais à partir de la requête.

Saga de POST /v1/orders, orchestré ici. Chaque étape est écrite dans orders.saga_log (GET /v1/orders/{id}),
est un span de la trace dans Jaeger, et chaque changement de statut publie un événement de commande (outbox, topic
orders) :
  0. même Idempotency-Key déjà utilisée -> cette commande (200) ; si son Saga s'était arrêté à mi-chemin, il est repris
  1. catalogue : prix actuel de chaque produit (produit inconnu ou inactif -> 422, rien d'écrit)
  2. commande (pending) + lignes + clé + order_created, en UNE transaction
  3. stock : réserver                  (Idempotency-Key = f"{key}:reserve")   409 -> commande cancelled, 409
  4. paiement : payer                  (Idempotency-Key = f"{key}:pay")
       refusé -> stock : libérer (compensation), statut payment_failed
  5. stock : confirmer, statut paid
Une dépendance tombée (timeout, circuit breaker ouvert) après l'étape 2 -> 503, et la commande reste pending avec
l'étape en échec dans sa trace. Elle n'est pas perdue : le même POST à nouveau, ou la tâche de reprise
(recover_stuck_orders,
toutes les quelques secondes), la reprend. Chaque appel est idempotent, donc un Saga repris ne réserve ni ne débite
jamais deux fois,
et finish() ne fait avancer qu'une commande pending, donc le statut final et son événement sont écrits une seule fois.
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
DOWN = (CircuitOpen, RetryableStatus, httpx.HTTPError)  # ce que lève une dépendance tombée ou trop lente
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
    """Un span par étape du Saga, dans la trace de la requête (les appels HTTP sont des spans enfants)."""
    if tracer is None:
        yield
        return
    with tracer.start_as_current_span(f"saga {step}") as current:
        current.set_attribute("order.id", order_id)
        yield


class SagaClients:
    """Les quatre dépendances du Saga. Une instance par processus : les circuit breakers et le token de service
    doivent survivre à une requête (un breaker qui oublie ses échecs ne s'ouvre jamais)."""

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
        """La ligne client d'un client connecté, reliée à son premier appel.

        1. déjà reliée : customers.user_id = sub
        2. sinon demander au service auth qui est l'appelant (son propre token) et faire correspondre l'email
        3. sinon créer la ligne, seulement quand il passe une commande (create=True)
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
                return []  # connecté mais n'a jamais commandé
            customer_id = customer.id  # quoi qu'il ait demandé, un client n'obtient que ses propres commandes
        orders = [to_out(o) for o in self.repository.list_recent(status, customer_id, limit, before, product_id)]
        self.repository.release_connection()  # avant l'envoi de la réponse, voir release_connection()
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
        """Renvoie (commande, créée). créée=False : la clé était déjà utilisée (HTTP 200)."""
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
            lines = await self.priced_lines(order)  # étape 1, avant toute écriture
            existing = self.repository.create_order(customer_id, lines, idempotency_key, order_event)  # étape 2
            created = existing is not None
            if not created:  # même clé envoyée deux fois en même temps : l'autre requête l'a créée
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
        """Étape 1 : le prix vient du catalogue, jamais du client."""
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
            # une fois par panne, pas une fois par nouvelle tentative
            self.repository.log_step(order.id, step, "failed", detail)
        log.warning("saga order %s: %s", order.id, detail, extra={"order_id": order.id})
        return DependencyUnavailable(
            f"{service} service unavailable, order {reference(order)} kept pending, retry later"
        )

    async def run_saga(self, order: Order, key: str) -> Order:
        """Étapes 3 à 5. Sans risque à relancer sur la même commande : chaque appel est idempotent."""
        items = [{"product_id": i.product_id, "quantity": i.quantity} for i in order.items]
        trace = {(s.step, s.outcome, s.detail) for s in self.repository.saga_of(order.id)}
        done = {(step, outcome) for step, outcome, _ in trace}  # un Saga repris saute ce qui est déjà fait
        token = await self.service_token()  # rend aussi la connexion à la base avant les appels

        if ("reserve_stock", "ok") not in done:
            with span("reserve_stock", order.id):  # étape 3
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
            with span("pay", order.id):  # étape 4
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

        with span("confirm", order.id):  # étape 5
            try:
                (await self.clients.stock.commit(order.id, token)).raise_for_status()
            except DOWN as exc:
                raise self._down(order, "confirm", "stock", exc) from exc
        self.repository.finish(order, "paid", [("confirm", "ok", "stock committed, order paid")], order_event)
        return order


async def recover_stuck_orders(repository: OrderRepository, clients: SagaClients, older_than_s: int) -> int:
    """Reprend les Sagas arrêtés à mi-chemin (statut pending depuis plus de older_than_s). Renvoie le nombre de Sagas
    terminés."""
    service = OrderService(repository, clients=clients)
    ended = 0
    for order, key in repository.stuck_orders(older_than_s):
        try:
            await service.run_saga(order, key)
        except DependencyUnavailable as exc:
            log.info("saga recovery: order %s still waiting (%s)", order.id, exc.detail)
            break  # la dépendance est toujours tombée : réessayer au prochain tour
        ended += order.status != "pending"
        log.info("saga recovery: order %s resumed, now %s", order.id, order.status, extra={"order_id": order.id})
    return ended
