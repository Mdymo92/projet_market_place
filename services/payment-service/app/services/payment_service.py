"""Business logic of the payment service (simulated payment, Saga step 2).

Rule of the brief: any amount above 200 EUR is refused (status failed, reason amount_above_limit).
A refused payment is still stored: it is a fact the Saga, the lake and the payment_failure alert need.
Idempotent on Idempotency-Key: the same key returns the same payment (200) and never charges twice.
Every new payment writes payment_succeeded or payment_failed in the outbox (topic payments, key order_id).
"""

from app.core.config import get_settings
from app.core.events import new_event
from app.models import Payment
from app.repositories.payment_repository import PaymentRepository
from app.schemas.payment import PaymentCreate, PaymentOut

PRODUCER = "payment"


def decide(amount_cents: int) -> tuple[str, str | None]:
    """Return (status, failure_reason). Brief: any amount above 200 EUR is refused."""
    if amount_cents > get_settings().max_amount_cents:
        return "failed", "amount_above_limit"
    return "succeeded", None


def payment_event(payment: Payment) -> dict:
    payload = {
        "payment_id": payment.id,
        "order_id": payment.order_id,
        "amount_cents": payment.amount_cents,
        "failure_reason": payment.failure_reason,
    }
    return new_event(f"payment_{payment.status}", PRODUCER, payload)


class PaymentService:
    def __init__(self, repository: PaymentRepository):
        self.repository = repository

    def pay(self, body: PaymentCreate, idempotency_key: str) -> tuple[PaymentOut, bool]:
        """Returns (payment, created). created=False: the key was already used, nothing charged."""
        existing = self.repository.by_idempotency_key(idempotency_key)
        if existing:
            return PaymentOut.model_validate(existing, from_attributes=True), False
        status, reason = decide(body.amount_cents)
        payment = Payment(
            order_id=body.order_id,
            amount_cents=body.amount_cents,
            status=status,
            failure_reason=reason,
            idempotency_key=idempotency_key,
        )
        stored = self.repository.add(payment, payment_event)
        if stored is None:  # a concurrent request with the same key won the race
            return PaymentOut.model_validate(
                self.repository.by_idempotency_key(idempotency_key), from_attributes=True
            ), False
        return PaymentOut.model_validate(stored, from_attributes=True), True

    def payments_of(self, order_id: int) -> list[PaymentOut]:
        return [PaymentOut.model_validate(p, from_attributes=True) for p in self.repository.of_order(order_id)]
