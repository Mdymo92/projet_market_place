"""Shape of a product document in the MongoDB collection catalog (validated by $jsonSchema, see mongo/01_catalog.js)."""

from datetime import datetime
from typing import Literal, TypedDict


class ProductDocument(TypedDict, total=False):
    product_id: int  # unique, assigned from the counters collection; link with orders and stock
    name: str
    category: str  # "Souris gamer filaire" | "Souris gamer sans fil"
    price_cents: int
    status: Literal["active", "inactive"]  # inactive = archived
    tags: list[str]
    description: str
    attributes: dict  # free per product: capteur, dpi_max, poids_g, connexion...
    indexed_at: datetime
