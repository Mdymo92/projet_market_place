"""Logique métier du service paiement (paiement simulé, étape 2 du Saga).

Règle du sujet : tout montant au-dessus de 200 EUR est refusé (statut failed, raison amount_above_limit).
Un paiement refusé est quand même enregistré : c'est un fait dont le Saga, le lake et l'alerte payment_failure ont
besoin.
Idempotent sur Idempotency-Key : la même clé renvoie le même paiement (200) et ne débite jamais deux fois.
Chaque nouveau paiement écrit payment_succeeded ou payment_failed dans l'outbox (topic payments, clé order_id).
"""

from app.core.config import get_settings
from app.core.events import new_event
from app.models import Payment
from app.repositories.payment_repository import PaymentRepository
from app.schemas.payment import PaymentCreate, PaymentOut

PRODUCER = "payment"


def decide(amount_cents: int) -> tuple[str, str | None]:
    """Renvoie (statut, raison_echec). Sujet : tout montant au-dessus de 200 EUR est refusé."""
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
        """Renvoie (paiement, créé). créé=False : la clé était déjà utilisée, rien de débité."""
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
        if stored is None:  # une requête concurrente avec la même clé a gagné la course
            return PaymentOut.model_validate(
                self.repository.by_idempotency_key(idempotency_key), from_attributes=True
            ), False
        return PaymentOut.model_validate(stored, from_attributes=True), True

    def payments_of(self, order_id: int) -> list[PaymentOut]:
        return [PaymentOut.model_validate(p, from_attributes=True) for p in self.repository.of_order(order_id)]
