"""Étape 1 du Saga : lire le prix actuel de chaque produit dans le catalogue (GraphQL)."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings

PRODUCT_QUERY = "query($id: Int!) { product(productId: $id) { productId priceCents status } }"


class CatalogClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("catalog", s.catalog_url, timeout_s=s.http_timeout_s)

    async def product(self, product_id: int, token: str) -> dict | None:
        resp = await self._http.post(
            "/graphql",
            json={"query": PRODUCT_QUERY, "variables": {"id": product_id}},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return resp.json()["data"]["product"]
