"""Access to the payments schema only (role payments_svc)."""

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
        """Store the payment and its event (topic payments, key order_id) in one transaction.

        Returns None if the same Idempotency-Key was stored in the meantime by a concurrent request
        (UNIQUE constraint): the caller then reads that payment instead.
        """
        self.session.add(payment)
        try:
            self.session.flush()  # gives payment.id, used in the event
            add_event(self.session, "payments", payment.order_id, event_for(payment))
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            return None
        return payment
