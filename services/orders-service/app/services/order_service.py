"""Business logic of the orders service (owner: Philip).

Who sees what (teacher's note on authentication):
  - staff and service accounts (orders:read) see every order;
  - a customer (orders:read_own) only sees their own orders, and orders for themself only.
    The customer is found from the token (sub = auth user id), never from the request.

Saga for POST /v1/orders (orchestrated here, every step written to orders.saga_log):
  0. same Idempotency-Key already used -> return the existing order (200)
  1. catalog: read the price of each product (unknown or inactive product -> 422)
  2. insert the order (status pending) + its lines + the idempotency key, in ONE transaction
  3. stock: reserve                              (Idempotency-Key = f"{key}:reserve")   409 -> order cancelled
  4. payment: pay                                (Idempotency-Key = f"{key}:pay")
       failed -> stock: release (compensation), status payment_failed
  5. stock: commit, status paid, publish order_paid to Kafka
A dependency down (CircuitOpen, timeout) -> DependencyUnavailable (503), stock released if reserved.
"""

from datetime import datetime

import httpx

from app.clients.auth_client import AuthClient
from app.clients.resilience import CircuitOpen
from app.exceptions import DependencyUnavailable, Forbidden, InvalidRequest, NotFound, NotImplementedYet
from app.models import Customer, Order
from app.repositories.order_repository import OrderRepository
from app.schemas.order import OrderCreate, OrderDetail, OrderItemOut, OrderOut, SagaStepOut
from app.security import Principal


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
    def __init__(self, repository: OrderRepository, auth: AuthClient | None = None):
        self.repository = repository
        self._auth = auth

    @property
    def auth(self) -> AuthClient:
        if self._auth is None:
            self._auth = AuthClient()
        return self._auth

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
        self, principal: Principal, status: str | None, customer_id: int | None, limit: int, before: datetime | None
    ) -> list[OrderOut]:
        if not self.sees_all(principal):
            customer = await self.customer_of(principal)
            if customer is None:
                return []  # logged in but never ordered
            customer_id = customer.id  # whatever was asked, a customer only gets their own orders
        return [to_out(o) for o in self.repository.list_recent(status, customer_id, limit, before)]

    async def get_order(self, principal: Principal, order_id: int) -> OrderDetail:
        order = self.repository.get(order_id)
        if order is None:
            raise NotFound("order not found")
        if not self.sees_all(principal):
            customer = await self.customer_of(principal)
            if customer is None or order.customer_id != customer.id:
                raise Forbidden("this order belongs to another customer")
        return OrderDetail(
            **to_out(order).model_dump(),
            items=[OrderItemOut.model_validate(i, from_attributes=True) for i in order.items],
            saga=[SagaStepOut.model_validate(s, from_attributes=True) for s in self.repository.saga_of(order.id)],
        )

    async def place_order(self, principal: Principal, order: OrderCreate, idempotency_key: str):
        if self.sees_all(principal):
            if order.customer_id is None:
                raise InvalidRequest("customer_id is required")
            customer_id = order.customer_id
        else:
            customer = await self.customer_of(principal, create=True)
            if order.customer_id is not None and order.customer_id != customer.id:
                raise Forbidden("a customer can only order for themself")
            customer_id = customer.id
        raise NotImplementedYet(f"Saga for customer {customer_id}: price -> reserve stock -> pay -> commit or release")
