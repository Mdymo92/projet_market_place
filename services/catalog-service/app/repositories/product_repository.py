"""Accès aux collections MongoDB catalog et counters seulement.

Les événements (product_updated) voyagent dans le document produit, dans un tableau `outbox`, écrit par la MÊME
mise à jour que le changement. MongoDB tourne ici en serveur unique (pas de replica set, donc pas de transaction
multi-documents), mais une mise à jour d'un document est atomique : le changement et son événement ne peuvent jamais
diverger.
Le relais (app/services/event_relay.py) envoie le tableau dans Kafka, puis en retire les événements envoyés.
"""

from pymongo import ReturnDocument
from pymongo.database import Database

from app.models.product import ProductDocument

HIDDEN = {"_id": 0, "outbox": 0}  # champs techniques, jamais montrés via GraphQL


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
        """Compteur atomique : deux responsables catalogue qui créent un produit en même temps obtiennent des ids
        différents."""
        doc = self.counters.find_one_and_update(
            {"_id": "product_id"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER
        )
        return doc["seq"]

    def insert(self, doc: ProductDocument) -> None:
        self.products.insert_one(dict(doc))  # une copie : insert_one ajoute _id au dict qu'on lui donne

    def update(self, product_id: int, fields: dict, event: dict | None) -> ProductDocument | None:
        """$set des champs et mise en file de l'événement, en une seule mise à jour atomique. None si le produit a
        disparu."""
        change: dict = {"$set": fields} if fields else {}
        if event is not None:
            change["$push"] = {"outbox": event}
        return self.products.find_one_and_update(
            {"product_id": product_id}, change, projection=HIDDEN, return_document=ReturnDocument.AFTER
        )

    def delete(self, product_id: int) -> bool:
        return self.products.delete_one({"product_id": product_id}).deleted_count == 1

    def delete_if_sent(self, product_id: int) -> bool:
        """Supprimer seulement si aucun événement n'attend dans le document : le supprimer les perdrait (vérification
        atomique)."""
        return self.products.delete_one({"product_id": product_id, "outbox.0": {"$exists": False}}).deleted_count == 1

    # ------------------------------------------------------------------ outbox (relais seulement)
    def pending_events(self, limit: int = 100) -> list[dict]:
        """Produits avec des événements pas encore envoyés : [{"product_id": .., "outbox": [événement, ...]}]."""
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
        """Retire les événements envoyés ; supprime le tableau vide pour que le snapshot du lake garde les champs
        habituels."""
        self.products.update_one({"product_id": product_id}, {"$pull": {"outbox": {"event_id": {"$in": event_ids}}}})
        self.products.update_one({"product_id": product_id, "outbox": {"$size": 0}}, {"$unset": {"outbox": ""}})
