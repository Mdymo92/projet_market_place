"""Forme d'un document produit dans la collection MongoDB catalog (validé par $jsonSchema, voir mongo/01_catalog.js)."""

from datetime import datetime
from typing import Literal, TypedDict


class ProductDocument(TypedDict, total=False):
    product_id: int  # unique, attribué depuis la collection counters ; lien avec les commandes et le stock
    name: str
    category: str  # "Souris gamer filaire" | "Souris gamer sans fil"
    price_cents: int
    status: Literal["active", "inactive"]  # inactive = archivé
    tags: list[str]
    description: str
    attributes: dict  # libre par produit : capteur, dpi_max, poids_g, connexion...
    indexed_at: datetime
