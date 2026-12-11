"""Product names and status from the catalog service (GraphQL), to label the lake's product ids."""

import time

from app.clients.resilience import ResilientClient
from app.core.config import get_settings

QUERY = "query($offset: Int) { products(limit: 100, offset: $offset) { total items { productId name status } } }"


class CatalogClient:
    """Names change rarely: one load of the whole catalog (2 pages of 100) every `cache_s` seconds."""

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
        """Products archived in the catalog (the lake may be a batch behind). A customer's token only sees
        active products: then an archived one is simply missing from names()."""
        await self.names(token)
        return self._archived
