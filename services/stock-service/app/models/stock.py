from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Stock(Base):
    __tablename__ = "stock"
    # ne jamais vendre ce qui n'est pas là
    __table_args__ = (CheckConstraint("quantity >= 0", name="stock_quantity_check"),)

    product_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # lien avec le catalogue, vérifié par le code
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("inventory.warehouses.id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
