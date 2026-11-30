"""Business logic of the payment service (owner: Philip).

The refusal rule is implemented. TODO: store the payment idempotently (same key -> same payment, 200)
and publish payment_succeeded / payment_failed to Kafka (topic payments, key order_id).
"""

from app.core.config import get_settings
from app.exceptions import NotImplementedYet
from app.repositories.payment_repository import PaymentRepository
from app.schemas.payment import PaymentCreate


def decide(amount_cents: int) -> tuple[str, str | None]:
    """Return (status, failure_reason). Brief: any amount above 200 EUR is refused."""
    if amount_cents > get_settings().max_amount_cents:
        return "failed", "amount_above_limit"
    return "succeeded", None


class PaymentService:
    def __init__(self, repository: PaymentRepository):
        self.repository = repository

    def pay(self, body: PaymentCreate, idempotency_key: str):
        status, reason = decide(body.amount_cents)
        raise NotImplementedYet(f"store payment ({status}, {reason}) idempotently + publish event")

    def payments_of(self, order_id: int):
        raise NotImplementedYet("payments of an order")
