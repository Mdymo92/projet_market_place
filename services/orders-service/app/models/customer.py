from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Customer(Base):
    """A customer of the shop. Their login is in the auth service (role customer): user_id = auth user id,
    filled by the orders service on the customer's first call (no foreign key across services)."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False)  # hashed from the lake staging zone
    user_id: Mapped[int | None] = mapped_column(Integer, unique=True)
