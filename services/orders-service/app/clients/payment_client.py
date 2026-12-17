"""Étape 3 du Saga : payer la commande (refusé au-dessus de 200 EUR)."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class PaymentClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("payment", s.payment_url, timeout_s=s.http_timeout_s)

    async def pay(self, order_id: int, amount_cents: int, idempotency_key: str, token: str):
        return await self._http.post(
            "/v1/payments",
            json={"order_id": order_id, "amount_cents": amount_cents},
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": idempotency_key},
        )
