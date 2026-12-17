"""Étapes 2 et 4 du Saga : réserver, libérer (compensation) ou confirmer le stock d'une commande."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class StockClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("stock", s.stock_url, timeout_s=s.http_timeout_s)

    async def reserve(self, order_id: int, items: list[dict], idempotency_key: str, token: str):
        return await self._http.post(
            "/v1/inventory/reservations",
            json={"order_id": order_id, "items": items},
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": idempotency_key},
        )

    async def release(self, order_id: int, token: str):
        return await self._http.post(
            f"/v1/inventory/reservations/{order_id}/release", headers={"Authorization": f"Bearer {token}"}
        )

    async def commit(self, order_id: int, token: str):
        return await self._http.post(
            f"/v1/inventory/reservations/{order_id}/commit", headers={"Authorization": f"Bearer {token}"}
        )
