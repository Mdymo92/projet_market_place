"""Business logic of the orders service (owner: Philip).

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

from app.exceptions import NotImplementedYet
from app.repositories.order_repository import OrderRepository
from app.schemas.order import OrderCreate


class OrderService:
    def __init__(self, repository: OrderRepository):
        self.repository = repository

    def list_orders(self, status: str | None, customer_id: int | None, limit: int, before: datetime | None):
        raise NotImplementedYet("list orders: repository.list_recent + customer names")

    def get_order(self, order_id: int):
        raise NotImplementedYet("order detail with items and saga steps")

    async def place_order(self, order: OrderCreate, idempotency_key: str):
        raise NotImplementedYet("Saga: price -> reserve stock -> pay -> commit or release")
