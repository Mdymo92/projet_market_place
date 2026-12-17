"""Appels au service commandes : un produit a-t-il déjà été commandé ? (alors archiver, jamais supprimer)."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class OrdersClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("orders", s.orders_url, timeout_s=s.http_timeout_s)

    async def was_ordered(self, product_id: int, token: str) -> bool:
        """GET /v1/orders?product_id=..&limit=1 : une commande suffit, quel que soit son statut."""
        resp = await self._http.get(
            "/v1/orders",
            params={"product_id": product_id, "limit": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return len(resp.json()) > 0
