"""Calls to the orders service: was a product already ordered? (then archive, never delete)."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class OrdersClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("orders", s.orders_url, timeout_s=s.http_timeout_s)

    async def was_ordered(self, product_id: int, token: str) -> bool:
        raise NotImplementedError("needs a product_id filter on GET /v1/orders (add it to the contract first)")
