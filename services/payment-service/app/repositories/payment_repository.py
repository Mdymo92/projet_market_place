"""Access to the payments schema only (role payments_svc)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Payment


class PaymentRepository:
    def __init__(self, session: Session):
        self.session = session

    def by_idempotency_key(self, key: str) -> Payment | None:
        return self.session.scalars(select(Payment).where(Payment.idempotency_key == key)).first()

    def of_order(self, order_id: int) -> list[Payment]:
        return list(self.session.scalars(select(Payment).where(Payment.order_id == order_id).order_by(Payment.id)))
