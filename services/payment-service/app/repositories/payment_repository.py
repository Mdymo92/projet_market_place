"""Accès au schéma payments seulement (rôle payments_svc)."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.events import add_event
from app.models import Payment


class PaymentRepository:
    def __init__(self, session: Session):
        self.session = session

    def by_idempotency_key(self, key: str) -> Payment | None:
        return self.session.scalars(select(Payment).where(Payment.idempotency_key == key)).first()

    def of_order(self, order_id: int) -> list[Payment]:
        return list(self.session.scalars(select(Payment).where(Payment.order_id == order_id).order_by(Payment.id)))

    def add(self, payment: Payment, event_for) -> Payment | None:
        """Enregistre le paiement et son événement (topic payments, clé order_id) en une transaction.

        Renvoie None si la même Idempotency-Key a été enregistrée entre-temps par une requête concurrente
        (contrainte UNIQUE) : l'appelant lit alors ce paiement à la place.
        """
        self.session.add(payment)
        try:
            self.session.flush()  # donne payment.id, utilisé dans l'événement
            add_event(self.session, "payments", payment.order_id, event_for(payment))
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            return None
        return payment
