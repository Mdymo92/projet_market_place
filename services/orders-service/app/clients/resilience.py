"""Résilience des appels aux autres services (volet 3) : timeout, retry, circuit breaker, bulkhead.

Un ResilientClient par dépendance, par exemple dans le service commandes :
    stock = ResilientClient("stock", settings.stock_url)
    resp = await stock.post("/v1/inventory/reservations", json=..., headers=...)

- timeout : chaque appel abandonne après `timeout_s` (2 s par défaut)
- retry : jusqu'à 3 tentatives avec un délai exponentiel, seulement sur erreur réseau et 502/503/504
- circuit breaker : après 5 échecs d'affilée le circuit s'ouvre pendant 30 s et les appels échouent tout de suite
  avec CircuitOpen (l'API répond 503 au lieu de rester bloquée) ; après 30 s un appel d'essai passe
  (semi-ouvert) : un succès ferme le circuit, un échec le rouvre pour 30 s de plus
- bulkhead : au plus `max_concurrent` appels en cours vers cette dépendance, pour qu'un service lent
  ne puisse pas occuper tous les workers de l'appelant
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pybreaker
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

log = logging.getLogger("resilience")


class CircuitOpen(Exception):
    """La dépendance est considérée comme tombée ; échouer tout de suite."""


class RetryableStatus(Exception):
    def __init__(self, response: httpx.Response):
        super().__init__(f"retryable status {response.status_code}")
        self.response = response


class ResilientClient:
    def __init__(
        self,
        name: str,
        base_url: str,
        timeout_s: float = 2.0,
        max_concurrent: int = 10,
        fail_max: int = 5,
        reset_timeout_s: int = 30,
        transport: httpx.AsyncBaseTransport | None = None,  # les tests injectent un faux transport
    ):
        self.name = name
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout_s, transport=transport)
        self._bulkhead = asyncio.Semaphore(max_concurrent)
        self.breaker = pybreaker.CircuitBreaker(fail_max=fail_max, reset_timeout=reset_timeout_s, name=name)

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if not self._allowed():
            raise CircuitOpen(self.name)
        async with self._bulkhead:
            try:
                async for attempt in AsyncRetrying(
                    stop=stop_after_attempt(3),
                    wait=wait_exponential(multiplier=0.2, max=2),
                    retry=retry_if_exception_type((httpx.TransportError, RetryableStatus)),
                    reraise=True,
                ):
                    with attempt:
                        response = await self._client.request(method, url, **kwargs)
                        if response.status_code in (502, 503, 504):
                            raise RetryableStatus(response)
                self._record_success()
                return response
            except (httpx.TransportError, RetryableStatus):
                self._record_failure()
                raise

    async def post(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def get(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def put(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("PUT", url, **kwargs)

    def _allowed(self) -> bool:
        """Fermé : oui. Ouvert : non, jusqu'à ce que reset_timeout soit passé ; ensuite semi-ouvert, un appel d'essai
        passe.

        pybreaker ne quitte l'état ouvert que dans breaker.call() : regarder current_state seul garderait
        le circuit ouvert pour toujours (trouvé par le test d'injection de pannes : paiement revenu, commandes
        toujours refusées).
        """
        if self.breaker.current_state != pybreaker.STATE_OPEN:
            return True
        opened_at = self.breaker._state_storage.opened_at  # UTC naïf, comme pybreaker l'écrit
        now = datetime.now(UTC).replace(tzinfo=None)
        if opened_at and now < opened_at + timedelta(seconds=self.breaker.reset_timeout):
            return False
        self.breaker.half_open()
        return True

    def _record_success(self) -> None:
        try:
            self.breaker.call(lambda: None)
        except pybreaker.CircuitBreakerError:
            pass

    def _record_failure(self) -> None:
        def fail():
            raise RuntimeError("call failed")

        try:
            self.breaker.call(fail)
        except (RuntimeError, pybreaker.CircuitBreakerError):
            pass
        log.warning("call to %s failed, breaker state=%s", self.name, self.breaker.current_state)

    async def aclose(self) -> None:
        await self._client.aclose()
