"""Calls to the stock service: create the stock lines of a new product, read them, remove them on delete."""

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
        """Every stock line (product_id, warehouse_id, quantity): about 600 rows, one call for the whole catalog."""
        resp = await self._http.get("/v1/inventory/stock", headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        return resp.json()

    async def remove_product(self, product_id: int, token: str) -> httpx.Response:
        """Drop the empty stock lines of a deleted product (204; 409 if units or reservations are left)."""
        headers = {"Authorization": f"Bearer {token}"}
        return await self._http.request("DELETE", f"/v1/inventory/{product_id}", headers=headers)
