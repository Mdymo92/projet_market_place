"""Access to the MongoDB collection catalog only."""

from pymongo import ReturnDocument
from pymongo.database import Database

from app.models.product import ProductDocument


class ProductRepository:
    def __init__(self, db: Database):
        self.products = db["catalog"]
        self.counters = db["counters"]

    def find(self, query: dict, limit: int, offset: int) -> list[ProductDocument]:
        return list(self.products.find(query, {"_id": 0}).sort("product_id", 1).skip(offset).limit(limit))

    def count(self, query: dict) -> int:
        return self.products.count_documents(query)

    def get(self, product_id: int) -> ProductDocument | None:
        return self.products.find_one({"product_id": product_id}, {"_id": 0})

    def categories(self) -> list[str]:
        return sorted(self.products.distinct("category"))

    def next_product_id(self) -> int:
        """Atomic counter: two catalog managers creating a product at once get different ids."""
        doc = self.counters.find_one_and_update(
            {"_id": "product_id"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER
        )
        return doc["seq"]
