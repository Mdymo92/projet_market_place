"""Access to the orders schema only (role orders_svc)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.events import add_event
from app.models import Customer, IdempotencyKey, Order, OrderItem, SagaStep


class OrderRepository:
    def __init__(self, session: Session):
        self.session = session

    def list_recent(
        self,
        status: str | None,
        customer_id: int | None,
        limit: int,
        before: datetime | None,
        product_id: int | None = None,
    ) -> list[Order]:
        query = select(Order).order_by(Order.created_at.desc()).limit(limit)
        if status:
            query = query.where(Order.status == status)
        if customer_id:
            query = query.where(Order.customer_id == customer_id)
        if before:
            query = query.where(Order.created_at < before)
        if product_id is not None:  # the catalog asks "was this product ever ordered?" before a delete
            lines = select(OrderItem.id).where(
                OrderItem.order_id == Order.id,
                OrderItem.order_created_at == Order.created_at,
                OrderItem.product_id == product_id,
            )
            query = query.where(lines.exists())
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

    def release_connection(self) -> None:
        """End the current (read) transaction: the connection goes back to the pool.

        Called before every call to another service and before the answer is sent. The routes are async and
        the database calls are not: a request that keeps its connection while it waits (for the stock or
        payment service, or for its answer to be written) leaves it checked out; 10 of them empty the pool and
        the 11th blocks the whole event loop on the pool checkout, so nothing can give a connection back.
        Seen twice: under the order load, then under 700 order lists sent at once through Kong.
        """
        self.session.commit()

    # ---------------------------------------------------------------- Saga
    def create_order(self, customer_id: int, lines: list[tuple[int, int, int]], key: str, event_for) -> Order | None:
        """Order (pending) + its lines + the Idempotency-Key + the order_created event, in ONE transaction.

        lines: (product_id, quantity, unit_price_cents). Returns None if a concurrent request already used
        the same key (primary key of idempotency_keys): the caller then reads that order instead.
        """
        order_id = self.session.execute(text("SELECT nextval('orders.orders_id_seq')")).scalar_one()
        order = Order(
            id=order_id,
            created_at=datetime.now(UTC),
            customer_id=customer_id,
            status="pending",
            total_cents=sum(q * p for _, q, p in lines),
        )
        order.items = [OrderItem(product_id=pid, quantity=q, unit_price_cents=p) for pid, q, p in lines]
        self.session.add(order)
        self.session.add(IdempotencyKey(key=key, order_id=order.id, order_created_at=order.created_at))
        try:
            self.session.flush()
            add_event(self.session, "orders", order.id, event_for(order))
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            return None
        return order

    def log_step(self, order_id: int, step: str, outcome: str, detail: str | None = None) -> None:
        self.session.add(SagaStep(order_id=order_id, step=step, outcome=outcome, detail=detail))
        self.session.commit()

    def finish(self, order: Order, status: str, steps: list[tuple[str, str, str | None]], event_for) -> bool:
        """pending -> final status, with its Saga steps and its event, in ONE transaction.

        The UPDATE only matches a pending order: if two runs of the same Saga finish together (a client retry
        and the recovery task), only one changes the status and only one event is published.
        """
        changed = self.session.execute(
            update(Order)
            .where(Order.id == order.id, Order.created_at == order.created_at, Order.status == "pending")
            .values(status=status)
        ).rowcount
        if changed:
            for step, outcome, detail in steps:
                self.session.add(SagaStep(order_id=order.id, step=step, outcome=outcome, detail=detail))
            order.status = status
            add_event(self.session, "orders", order.id, event_for(order))
        self.session.commit()
        self.session.refresh(order)
        return bool(changed)

    def stuck_orders(self, older_than_s: int, limit: int = 20) -> list[tuple[Order, str]]:
        """Orders whose Saga stopped half way (a dependency was down), with their Idempotency-Key."""
        query = (
            select(Order, IdempotencyKey.key)
            .join(
                IdempotencyKey,
                (IdempotencyKey.order_id == Order.id) & (IdempotencyKey.order_created_at == Order.created_at),
            )
            .where(Order.status == "pending", Order.created_at < func.now() - timedelta(seconds=older_than_s))
            .order_by(Order.created_at)
            .limit(limit)
        )
        return [(o, k) for o, k in self.session.execute(query)]

    def key_of(self, order: Order) -> str | None:
        return self.session.scalars(select(IdempotencyKey.key).where(IdempotencyKey.order_id == order.id)).first()
