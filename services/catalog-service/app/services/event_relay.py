"""Send the product_updated events waiting in the product documents to Kafka (topic product_updated).

Same idea as the outbox relay of the SQL services (app/core/events.py), with MongoDB: the events are in
the `outbox` array of each changed product (see app/repositories/product_repository.py). Kafka down: the
catalog keeps answering, the events wait in the documents and leave when Kafka is back. At least once:
a crash between the send and the pull sends an event again, consumers drop an event_id they know.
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
    """Time from the change (occurred_at) to Kafka's acknowledgement: how long other teams wait for a new price."""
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
        self.producer = producer  # tests give a fake one

    def _fetch(self) -> list[dict]:
        # one query per round (an aggregate for the gauge as well cost a second one, twice a second)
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
        """Send what is waiting; returns how many events were published."""
        docs = await asyncio.to_thread(self._fetch)
        if not docs:
            return 0
        if self.producer is None:
            await self._connect()
        sent = 0
        for doc in docs:
            key = str(doc["product_id"]).encode()  # key = product_id: the events of a product stay in order
            futures = [await self.producer.send(TOPIC, json.dumps(e).encode(), key=key) for e in doc["outbox"]]
            await asyncio.gather(*futures)  # acknowledged by Kafka before they leave the document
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
            except Exception as exc:  # Kafka or MongoDB down: keep the events, retry later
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
