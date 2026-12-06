"""Access to the MongoDB collections catalog and counters only.

Events (product_updated) ride inside the product document, in an `outbox` array, written by the SAME
update as the change. MongoDB runs as a single server here (no replica set, so no multi-document
transaction), but one update of one document is atomic: the change and its event can never disagree.
The relay (app/services/event_relay.py) sends the array to Kafka, then pulls the sent events out of it.
"""

from pymongo import ReturnDocument
from pymongo.database import Database

from app.models.product import ProductDocument

HIDDEN = {"_id": 0, "outbox": 0}  # technical fields, never shown through GraphQL


class ProductRepository:
    def __init__(self, db: Database):
        self.products = db["catalog"]
        self.counters = db["counters"]

    def find(self, query: dict, limit: int, offset: int) -> list[ProductDocument]:
        return list(self.products.find(query, HIDDEN).sort("product_id", 1).skip(offset).limit(limit))

    def count(self, query: dict) -> int:
        return self.products.count_documents(query)

    def get(self, product_id: int) -> ProductDocument | None:
        return self.products.find_one({"product_id": product_id}, HIDDEN)

    def categories(self) -> list[str]:
        return sorted(self.products.distinct("category"))

    def next_product_id(self) -> int:
        """Atomic counter: two catalog managers creating a product at once get different ids."""
        doc = self.counters.find_one_and_update(
            {"_id": "product_id"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER
        )
        return doc["seq"]

    def insert(self, doc: ProductDocument) -> None:
        self.products.insert_one(dict(doc))  # a copy: insert_one adds _id to the dict it is given

    def update(self, product_id: int, fields: dict, event: dict | None) -> ProductDocument | None:
        """$set the fields and queue the event, in one atomic update. None if the product is gone."""
        change: dict = {"$set": fields} if fields else {}
        if event is not None:
            change["$push"] = {"outbox": event}
        return self.products.find_one_and_update(
            {"product_id": product_id}, change, projection=HIDDEN, return_document=ReturnDocument.AFTER
        )

    def delete(self, product_id: int) -> bool:
        return self.products.delete_one({"product_id": product_id}).deleted_count == 1

    def delete_if_sent(self, product_id: int) -> bool:
        """Delete only if no event waits in the document: deleting it would lose them (atomic check)."""
        return self.products.delete_one({"product_id": product_id, "outbox.0": {"$exists": False}}).deleted_count == 1

    # ------------------------------------------------------------------ outbox (relay only)
    def pending_events(self, limit: int = 100) -> list[dict]:
        """Products with events not sent yet: [{"product_id": .., "outbox": [event, ...]}]."""
        return list(
            self.products.find({"outbox.0": {"$exists": True}}, {"_id": 0, "product_id": 1, "outbox": 1})
            .sort("product_id", 1)
            .limit(limit)
        )

    def count_pending_events(self) -> int:
        rows = self.products.aggregate(
            [
                {"$match": {"outbox.0": {"$exists": True}}},
                {"$group": {"_id": None, "n": {"$sum": {"$size": "$outbox"}}}},
            ]
        )
        return next(iter(rows), {"n": 0})["n"]

    def mark_sent(self, product_id: int, event_ids: list[str]) -> None:
        """Pull the sent events; drop the empty array so the lake snapshot keeps the usual fields."""
        self.products.update_one({"product_id": product_id}, {"$pull": {"outbox": {"event_id": {"$in": event_ids}}}})
        self.products.update_one({"product_id": product_id, "outbox": {"$size": 0}}, {"$unset": {"outbox": ""}})
