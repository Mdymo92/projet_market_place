"""Noms et statut des produits depuis le service catalogue (GraphQL), pour nommer les ids produits du lake."""

import time

from app.clients.resilience import ResilientClient
from app.core.config import get_settings

QUERY = "query($offset: Int) { products(limit: 100, offset: $offset) { total items { productId name status } } }"


class CatalogClient:
    """Les noms changent rarement : un chargement de tout le catalogue (2 pages de 100) toutes les `cache_s`
    secondes."""

    def __init__(self, http: ResilientClient | None = None, cache_s: float = 300.0):
        s = get_settings()
        self._http = http or ResilientClient("catalog", s.catalog_url, timeout_s=s.http_timeout_s)
        self.cache_s = cache_s
        self._names: dict[int, str] = {}
        self._archived: set[int] = set()
        self._loaded_at = 0.0

    async def names(self, token: str) -> dict[int, str]:
        if self._names and time.monotonic() - self._loaded_at < self.cache_s:
            return self._names
        names, archived, offset, total = {}, set(), 0, 1
        while offset < total:
            resp = await self._http.post(
                "/graphql",
                json={"query": QUERY, "variables": {"offset": offset}},
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            page = resp.json()["data"]["products"]
            names.update({p["productId"]: p["name"] for p in page["items"]})
            archived |= {p["productId"] for p in page["items"] if p.get("status") == "inactive"}
            total, offset = page["total"], offset + 100
        self._names, self._archived, self._loaded_at = names, archived, time.monotonic()
        return names

    async def archived(self, token: str) -> set[int]:
        """Produits archivés dans le catalogue (le lake peut avoir un batch de retard). Le token d'un client ne voit
        que les produits actifs : un produit archivé manque alors simplement dans names()."""
        await self.names(token)
        return self._archived
