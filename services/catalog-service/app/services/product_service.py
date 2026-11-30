"""Business logic of the catalog (owner: Philip). Reads are implemented, writes are TODO:

create  = next_product_id, insert, then PUT /v1/inventory/{id} on the stock service for each warehouse
update  = $set the changed fields, publish product_updated to Kafka (the lake keeps the price history)
archive = status inactive
delete  = ask the orders service if the product was ever ordered: yes -> archive, no -> delete
"""

from app.exceptions import NotFound, NotImplementedYet
from app.repositories.product_repository import ProductRepository
from app.schemas.product import to_graphql, to_mongo_filter


class ProductService:
    def __init__(self, repository: ProductRepository):
        self.repository = repository

    def list_products(self, filter: dict | None, limit: int, offset: int, active_only: bool = False) -> dict:
        query = to_mongo_filter(filter)
        if active_only:  # shop view: an archived product is not for sale
            query["status"] = "active"
        docs = self.repository.find(query, min(limit, 100), offset)
        return {"items": [to_graphql(d) for d in docs], "total": self.repository.count(query)}

    def get_product(self, product_id: int, active_only: bool = False) -> dict | None:
        doc = self.repository.get(product_id)
        if not doc or (active_only and doc["status"] != "active"):
            return None
        return to_graphql(doc)

    def categories(self) -> list[str]:
        return self.repository.categories()

    def create_product(self, data: dict) -> dict:
        raise NotImplementedYet("create product: counter, insert, stock lines")

    def update_product(self, product_id: int, data: dict) -> dict:
        if not self.repository.get(product_id):
            raise NotFound(f"product {product_id} not found")
        raise NotImplementedYet("update product + product_updated event")

    def archive_product(self, product_id: int) -> dict:
        raise NotImplementedYet("archive product (status inactive)")

    def delete_product(self, product_id: int) -> dict:
        raise NotImplementedYet("delete, or archive if already ordered")
