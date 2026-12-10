"""Mapping between the MongoDB document and the GraphQL Product type of the contract."""

from app.models.product import ProductDocument


def to_graphql(doc: ProductDocument) -> dict:
    return {
        "productId": doc["product_id"],
        "name": doc["name"],
        "category": doc["category"],
        "priceCents": doc["price_cents"],
        "status": doc["status"],
        "tags": doc.get("tags", []),
        "description": doc.get("description"),
        "attributes": doc.get("attributes"),
        "stock": None,  # TODO: ask the stock service (one call per page, not per product)
        "indexedAt": doc.get("indexed_at"),
    }


def to_mongo_filter(f: dict | None) -> dict:
    f = f or {}
    query: dict = {}
    if f.get("category"):
        query["category"] = f["category"]
    if f.get("status"):
        query["status"] = f["status"]
    if f.get("maxPriceCents") is not None:
        query["price_cents"] = {"$lte": f["maxPriceCents"]}
    if f.get("search"):
        query["$text"] = {"$search": f["search"]}
    return query


# GraphQL ProductInput / ProductUpdate field -> MongoDB field
INPUT_FIELDS = {
    "name": "name",
    "category": "category",
    "priceCents": "price_cents",
    "status": "status",
    "tags": "tags",
    "description": "description",
    "attributes": "attributes",
}


def to_mongo_fields(data: dict) -> dict:
    """Fields sent by the client, MongoDB names. A field left out or null is left unchanged."""
    fields = {INPUT_FIELDS[k]: v for k, v in data.items() if k in INPUT_FIELDS and v is not None}
    for key in ("name", "category", "description"):
        if isinstance(fields.get(key), str):
            fields[key] = fields[key].strip()
    return fields
