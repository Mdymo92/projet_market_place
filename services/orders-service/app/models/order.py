from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.customer import Customer

ORDER_STATUSES = ("pending", "paid", "preparing", "payment_failed", "delivered", "cancelled")


class Order(Base):
    """Partitionnée par mois sur created_at (voir alembic/versions/0001) : la clé primaire inclut created_at."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_cents >= 0", name="orders_total_cents_check"),
        {"postgresql_partition_by": "RANGE (created_at)"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, server_default=func.now())
    customer_id: Mapped[int] = mapped_column(ForeignKey("orders.customers.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    total_cents: Mapped[int] = mapped_column(Integer, nullable=False)

    customer: Mapped["Customer"] = relationship(lazy="joined")
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", lazy="selectin")


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        ForeignKeyConstraint(["order_id", "order_created_at"], ["orders.orders.id", "orders.orders.created_at"]),
        CheckConstraint("quantity > 0"),
        CheckConstraint("unit_price_cents >= 0"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    order_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    product_id: Mapped[int] = mapped_column(Integer, nullable=False)  # lien avec le catalogue, vérifié par le code
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_cents: Mapped[int] = mapped_column(Integer, nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")


class IdempotencyKey(Base):
    """Le même POST /v1/orders deux fois = une commande. Table à part : un UNIQUE sur orders aurait besoin de
    created_at."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    order_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SagaStep(Base):
    """Trace de chaque étape et compensation du Saga, montrée dans GET /v1/orders/{id}."""

    __tablename__ = "saga_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    order_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    step: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    detail: Mapped[str | None] = mapped_column(String)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
