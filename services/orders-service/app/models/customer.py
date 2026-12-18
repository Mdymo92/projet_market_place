from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Customer(Base):
    """Un client de la boutique. Son login est dans le service auth (rôle customer) : user_id = id utilisateur auth,
    rempli par le service commandes au premier appel du client (pas de clé étrangère entre services)."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False)  # hashé à partir de la zone staging du lake
    user_id: Mapped[int | None] = mapped_column(Integer, unique=True)
