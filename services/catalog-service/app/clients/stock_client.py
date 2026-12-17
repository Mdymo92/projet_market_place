"""Appels au service stock : créer les lignes de stock d'un nouveau produit, les lire, les retirer à la suppression."""

import httpx

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class StockClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("stock", s.stock_url, timeout_s=s.http_timeout_s)

    async def set_stock(self, product_id: int, warehouse_id: int, quantity: int, token: str):
        return await self._http.put(
            f"/v1/inventory/{product_id}",
            json={"warehouse_id": warehouse_id, "quantity": quantity},
            headers={"Authorization": f"Bearer {token}"},
        )

    async def stock_lines(self, token: str) -> list[dict]:
        """Chaque ligne de stock (product_id, warehouse_id, quantity) : environ 600 lignes, un seul appel pour tout le
        catalogue."""
        resp = await self._http.get("/v1/inventory/stock", headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        return resp.json()

    async def remove_product(self, product_id: int, token: str) -> httpx.Response:
        """Retire les lignes de stock vides d'un produit supprimé (204 ; 409 s'il reste des unités ou des
        réservations)."""
        headers = {"Authorization": f"Bearer {token}"}
        return await self._http.request("DELETE", f"/v1/inventory/{product_id}", headers=headers)
