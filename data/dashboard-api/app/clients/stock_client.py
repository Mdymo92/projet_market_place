"""Remaining stock through the stock service API (slide 6: never in its database)."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class StockClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("stock", s.stock_url, timeout_s=s.http_timeout_s)

    async def low_stock(self, threshold: int, token: str) -> list[dict]:
        resp = await self._http.get(
            "/v1/inventory/stock", params={"below": threshold}, headers={"Authorization": f"Bearer {token}"}
        )
        resp.raise_for_status()
        return resp.json()

    async def warehouses(self, token: str) -> list[dict]:
        resp = await self._http.get("/v1/warehouses", headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        return resp.json()
