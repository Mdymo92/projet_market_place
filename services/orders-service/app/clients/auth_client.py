"""Service auth : token service_account court pour les appels aux autres services (slide 11),
et le profil d'un client, lu avec le token du client lui-même."""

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
            json={"client_id": s.orders_service_client_id},
            headers={"X-API-Key": s.orders_service_api_key},
        )
        resp.raise_for_status()
        body = resp.json()
        self._token, self._expires_at = body["access_token"], time.time() + body["expires_in"]
        return self._token

    async def me(self, user_token: str) -> dict:
        """GET /v1/auth/me avec le token de l'appelant : {id, email, name, roles}."""
        resp = await self._http.get("/v1/auth/me", headers={"Authorization": f"Bearer {user_token}"})
        resp.raise_for_status()
        return resp.json()
