"""In-memory stand-ins for the database and the four services the Saga calls.

FakeStock and FakePayment follow the same rules as the real services (all-or-nothing reservation, refusal
above 200 EUR, same Idempotency-Key = same answer with 200), so the Saga tests check the orchestration:
which call, in which order, which compensation, which final status and which events.
"""

from datetime import UTC, datetime
from itertools import count
from types import SimpleNamespace

import httpx

PRICES = {1: 3999, 2: 4999, 3: 15999, 4: 9999}  # product 4 is inactive
NOW = datetime(2026, 12, 5, tzinfo=UTC)


def response(status: int, body) -> httpx.Response:
    return httpx.Response(status, json=body, request=httpx.Request("POST", "http://fake"))


class Down:
    """Mixin: when .down is True, every call fails like a service that is not answering."""

    down = False

    def check(self):
        if self.down:
            raise httpx.ConnectError("service down")


class FakeAuth(Down):
    """GET /v1/auth/me: user 7 is client1@example.com, user 8 has never ordered."""

    profiles = {
        "7": {"email": "client1@example.com", "name": "Client 1"},
        "8": {"email": "new@example.com", "name": "Neo"},
    }

    async def me(self, user_token):
        from app.security import decode_token

        return self.profiles[decode_token(user_token).subject]

    async def service_token(self):
        self.check()
        return "service-token"


class FakeCatalog(Down):
    async def product(self, product_id, token):
        self.check()
        if product_id not in PRICES:
            return None
        return {
            "productId": product_id,
            "priceCents": PRICES[product_id],
            "status": "inactive" if product_id == 4 else "active",
        }


class FakeStock(Down):
    def __init__(self, stock=None):
        self.stock = dict(stock or {1: 10, 2: 10, 3: 10})
        self.reservations = {}  # order_id -> {"key", "items", "status"}
        self.calls = []

    async def reserve(self, order_id, items, key, token):
        self.calls.append(("reserve", order_id))
        self.check()
        for r in self.reservations.values():
            if r["key"] == key:
                return response(200, self._out(order_id, r))
        if any(self.stock.get(i["product_id"], 0) < i["quantity"] for i in items):
            return response(409, {"detail": "not enough stock for product", "code": "conflict"})
        for i in items:
            self.stock[i["product_id"]] -= i["quantity"]
        self.reservations[order_id] = {"key": key, "items": items, "status": "reserved"}
        return response(201, self._out(order_id, self.reservations[order_id]))

    async def release(self, order_id, token):
        self.calls.append(("release", order_id))
        self.check()
        r = self.reservations[order_id]
        if r["status"] == "reserved":
            for i in r["items"]:
                self.stock[i["product_id"]] += i["quantity"]
            r["status"] = "released"
        return response(200, self._out(order_id, r))

    async def commit(self, order_id, token):
        self.calls.append(("commit", order_id))
        self.check()
        self.reservations[order_id]["status"] = "committed"
        return response(200, self._out(order_id, self.reservations[order_id]))

    @staticmethod
    def _out(order_id, r):
        return [
            {"id": n, "order_id": order_id, "warehouse_id": 1, "status": r["status"], **i}
            for n, i in enumerate(r["items"], 1)
        ]


class FakePayment(Down):
    def __init__(self):
        self.payments = {}  # key -> payment
        self.calls = 0

    async def pay(self, order_id, amount_cents, key, token):
        self.calls += 1
        self.check()
        if key in self.payments:
            return response(200, self.payments[key])
        refused = amount_cents > 20_000
        payment = {
            "id": len(self.payments) + 1,
            "order_id": order_id,
            "amount_cents": amount_cents,
            "status": "failed" if refused else "succeeded",
            "failure_reason": "amount_above_limit" if refused else None,
        }
        self.payments[key] = payment
        return response(201, payment)


def make_order(order_id: int, customer_id: int, status="delivered", items=(), total=5999):
    customer = SimpleNamespace(id=customer_id, name=f"Client {customer_id}")
    return SimpleNamespace(
        id=order_id,
        created_at=NOW,
        customer_id=customer_id,
        customer=customer,
        status=status,
        total_cents=total,
        items=list(items),
    )


class FakeRepository:
    """Customer 1 (client1@example.com) has orders 10 and 11, customer 2 has order 20 (one line of product 3)."""

    def __init__(self):
        line = SimpleNamespace(product_id=3, quantity=1, unit_price_cents=15999)
        self.orders = [make_order(10, 1), make_order(11, 1), make_order(20, 2, items=[line])]
        self.customers = {
            1: SimpleNamespace(id=1, name="Client 1", email="client1@example.com", user_id=None),
            2: SimpleNamespace(id=2, name="Client 2", email="client2@example.com", user_id=None),
        }
        self.keys = {}  # Idempotency-Key -> order
        self.saga = []  # (order_id, step, outcome, detail)
        self.events = []  # what went to the outbox
        self.listed_for = []
        self.released = 0  # release_connection() calls: a request must not keep its connection
        self._ids = count(100)

    def list_recent(self, status, customer_id, limit, before, product_id=None):
        self.listed_for.append(customer_id)
        return [
            o
            for o in self.orders
            if (customer_id is None or o.customer_id == customer_id)
            and (product_id is None or any(i.product_id == product_id for i in o.items))
        ][:limit]

    def get(self, order_id):
        return next((o for o in self.orders if o.id == order_id), None)

    def saga_of(self, order_id):
        return [SimpleNamespace(step=s, outcome=o, detail=d, at=NOW) for i, s, o, d in self.saga if i == order_id]

    def customer_by_user_id(self, user_id):
        return next((c for c in self.customers.values() if c.user_id == user_id), None)

    def customer_by_email(self, email):
        return next((c for c in self.customers.values() if c.email == email), None)

    def link_customer(self, customer, user_id):
        customer.user_id = user_id
        return customer

    def create_customer(self, name, email, user_id):
        customer = SimpleNamespace(id=len(self.customers) + 1, name=name, email=email, user_id=user_id)
        self.customers[customer.id] = customer
        return customer

    # Saga
    def release_connection(self):
        self.released += 1

    def find_by_idempotency_key(self, key):
        return self.keys.get(key)

    def create_order(self, customer_id, lines, key, event_for):
        items = [SimpleNamespace(product_id=p, quantity=q, unit_price_cents=u) for p, q, u in lines]
        order = make_order(next(self._ids), customer_id, "pending", items, sum(q * u for _, q, u in lines))
        self.orders.append(order)
        self.keys[key] = order
        self.events.append(event_for(order))
        return order

    def log_step(self, order_id, step, outcome, detail=None):
        self.saga.append((order_id, step, outcome, detail))

    def finish(self, order, status, steps, event_for):
        if order.status != "pending":
            return False
        for step in steps:
            self.log_step(order.id, *step)
        order.status = status
        self.events.append(event_for(order))
        return True

    def stuck_orders(self, older_than_s, limit=20):
        return [(o, k) for k, o in self.keys.items() if o.status == "pending"]

    def steps(self, order_id):
        return [(s, o) for i, s, o, _ in self.saga if i == order_id]
