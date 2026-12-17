"""Envoie dans Kafka (topic product_updated) les événements product_updated qui attendent dans les documents produits.

Même idée que le relais outbox des services SQL (app/core/events.py), avec MongoDB : les événements sont dans
le tableau `outbox` de chaque produit modifié (voir app/repositories/product_repository.py). Kafka tombé : le
catalogue continue de répondre, les événements attendent dans les documents et partent quand Kafka revient. At least
once :
un crash entre l'envoi et le retrait renvoie un événement, les consommateurs écartent un event_id qu'ils connaissent.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime

from app.core.events import OUTBOX_PENDING
from app.core.metrics import EVENT_DELAY

log = logging.getLogger("events")
TOPIC = "product_updated"


def observe_delay(event: dict, acked: datetime) -> None:
    """Temps entre le changement (occurred_at) et l'acquittement de Kafka : combien de temps les autres équipes
    attendent un nouveau prix."""
    try:
        occurred = datetime.fromisoformat(event["occurred_at"])
    except (KeyError, TypeError, ValueError):
        return
    EVENT_DELAY.observe(max(0.0, (acked - occurred).total_seconds()))


class MongoOutboxRelay:
    def __init__(self, repository_factory, bootstrap: str, interval_s: float = 0.5, producer=None):
        self.repository_factory = repository_factory
        self.bootstrap = bootstrap
        self.interval_s = interval_s
        self.producer = producer  # les tests en donnent un faux

    def _fetch(self) -> list[dict]:
        # une requête par tour (un aggregate pour la jauge en coûtait une deuxième, deux fois par seconde)
        docs = self.repository_factory().pending_events()
        if OUTBOX_PENDING is not None:
            OUTBOX_PENDING.set(sum(len(d["outbox"]) for d in docs))
        return docs

    async def _connect(self) -> None:
        from aiokafka import AIOKafkaProducer

        producer = AIOKafkaProducer(bootstrap_servers=self.bootstrap, acks="all", linger_ms=5)
        await producer.start()
        self.producer = producer
        log.info("catalog outbox relay connected to kafka %s", self.bootstrap)

    async def publish_once(self) -> int:
        """Envoie ce qui attend ; renvoie le nombre d'événements publiés."""
        docs = await asyncio.to_thread(self._fetch)
        if not docs:
            return 0
        if self.producer is None:
            await self._connect()
        sent = 0
        for doc in docs:
            key = str(doc["product_id"]).encode()  # clé = product_id : les événements d'un produit restent dans l'ordre
            futures = [await self.producer.send(TOPIC, json.dumps(e).encode(), key=key) for e in doc["outbox"]]
            await asyncio.gather(*futures)  # acquittés par Kafka avant de quitter le document
            acked = datetime.now(UTC)
            for e in doc["outbox"]:
                observe_delay(e, acked)
            ids = [e["event_id"] for e in doc["outbox"]]
            await asyncio.to_thread(self.repository_factory().mark_sent, doc["product_id"], ids)
            sent += len(ids)
        return sent

    async def run(self) -> None:
        while True:
            try:
                if not await self.publish_once():
                    await asyncio.sleep(self.interval_s)
            except asyncio.CancelledError:
                break
            except Exception as exc:  # Kafka ou MongoDB tombé : garder les événements, réessayer plus tard
                log.warning("catalog outbox relay: %s: %s, retry in 5 s", type(exc).__name__, exc)
                await self._close()
                await asyncio.sleep(5)
        await self._close()

    async def _close(self) -> None:
        if self.producer is not None:
            try:
                await self.producer.stop()
            except Exception:  # noqa: BLE001 - already broken, nothing more to do
                pass
            self.producer = None
