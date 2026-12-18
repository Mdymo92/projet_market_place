"""Service auth : token service_account court du service catalogue (client catalog-service).

catalog_manager peut modifier les produits mais ni le stock ni les commandes : les lignes de stock d'un nouveau
produit et la
vérification "a-t-il été commandé ?" sont faites par le service catalogue lui-même, avec son propre compte technique.
"""

import time

from app.clients.resilience import ResilientClient
from app.core.config import get_settings


class AuthClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("auth", s.auth_url, timeout_s=s.http_timeout_s)
        self._token: str | None = None
        self._expires_at = 0.0

    async def service_token(self) -> str:
        if self._token and time.time() < self._expires_at - 30:
            return self._token
        s = get_settings()
        resp = await self._http.post(
            "/v1/auth/token",
            json={"client_id": s.catalog_service_client_id},
            headers={"X-API-Key": s.catalog_service_api_key},
        )
        resp.raise_for_status()
        body = resp.json()
        self._token, self._expires_at = body["access_token"], time.time() + body["expires_in"]
        return self._token
