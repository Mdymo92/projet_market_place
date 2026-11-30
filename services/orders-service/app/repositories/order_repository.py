"""Access to the orders schema only (role orders_svc)."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer, IdempotencyKey, Order, SagaStep


class OrderRepository:
    def __init__(self, session: Session):
        self.session = session

    def list_recent(
        self, status: str | None, customer_id: int | None, limit: int, before: datetime | None
    ) -> list[Order]:
        query = select(Order).order_by(Order.created_at.desc()).limit(limit)
        if status:
            query = query.where(Order.status == status)
        if customer_id:
            query = query.where(Order.customer_id == customer_id)
        if before:
            query = query.where(Order.created_at < before)
        return list(self.session.scalars(query))

    def get(self, order_id: int) -> Order | None:
        return self.session.scalars(select(Order).where(Order.id == order_id)).first()

    def find_by_idempotency_key(self, key: str) -> Order | None:
        found = self.session.get(IdempotencyKey, key)
        return self.get(found.order_id) if found else None

    def customer_by_user_id(self, user_id: int) -> Customer | None:
        return self.session.scalars(select(Customer).where(Customer.user_id == user_id)).first()

    def customer_by_email(self, email: str) -> Customer | None:
        return self.session.scalars(select(Customer).where(Customer.email == email)).first()

    def link_customer(self, customer: Customer, user_id: int) -> Customer:
        customer.user_id = user_id
        self.session.commit()
        return customer

    def create_customer(self, name: str, email: str, user_id: int) -> Customer:
        customer = Customer(name=name, email=email, user_id=user_id)
        self.session.add(customer)
        self.session.commit()
        return customer

    def saga_of(self, order_id: int) -> list[SagaStep]:
        return list(self.session.scalars(select(SagaStep).where(SagaStep.order_id == order_id).order_by(SagaStep.id)))
