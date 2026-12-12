"""Kafka events through a transactional outbox (orders, stock and payment services).

Why an outbox: the business change (an order paid, a stock line decremented, a payment stored) and its
event must never disagree. A service writes the event in its own `outbox` table, in the SAME database
transaction as the change; a background task (OutboxRelay) then publishes the rows to Kafka and marks them
published. If Kafka is down, requests still succeed and the events wait in the table: they leave as soon as
Kafka is back. Delivery is at least once (a crash between the send and the mark sends a row again): every
event carries an `event_id` and consumers drop an id they already know.

    add_event(session, "orders", order_id, new_event("order_paid", "orders", payload))   # before commit
    app = FastAPI(lifespan=background(OutboxRelay(get_engine, settings.kafka_bootstrap).run))       # main.py

The `outbox` table is made by each service's Alembic migration (unqualified name: the service's role has
its own schema first in its search_path). Imports are lazy: services without an outbox carry this file
(it is part of the kit) without needing SQLAlchemy or aiokafka.
"""

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

log = logging.getLogger("events")

try:  # gauge read by Prometheus (/metrics): events waiting for Kafka
    from prometheus_client import Gauge

    OUTBOX_PENDING = Gauge("outbox_pending_events", "Events written in the outbox and not yet published to Kafka")
except ImportError:  # pragma: no cover
    OUTBOX_PENDING = None


def new_event(event_type: str, producer: str, payload: dict) -> dict:
    """The envelope every contract in contracts/events/ asks for."""
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": producer,
        "payload": payload,
    }


def add_event(session, topic: str, key, event: dict) -> None:
    """Write the event in the outbox, inside the caller's transaction (the caller commits)."""
    from sqlalchemy import text

    session.execute(
        text("INSERT INTO outbox (event_id, topic, key, value) VALUES (:id, :topic, :key, CAST(:value AS jsonb))"),
        {"id": event["event_id"], "topic": topic, "key": str(key), "value": json.dumps(event)},
    )


class OutboxRelay:
    """Publish the outbox to Kafka, oldest first (keeps the order of events of one key).

    Several instances of a service can run (orders-service has two behind Kong): each runs a relay, but
    only one publishes at a time. A round takes a PostgreSQL advisory lock for its transaction
    (pg_try_advisory_xact_lock); a relay that does not get it skips the round. Two relays reading the same
    rows would send every event twice and could interleave the events of one order. If the instance holding
    the lock dies, PostgreSQL ends its transaction and the lock with it: the other relay takes over at its
    next round, and rows sent but not yet marked are sent again (at least once, deduplicated on event_id).
    """

    # one lock per schema: orders, inventory and payments relays never wait for each other
    LOCK = "SELECT pg_try_advisory_xact_lock(hashtext(current_schema() || '.outbox_relay'))"

    def __init__(self, engine_factory, bootstrap: str, interval_s: float = 0.5, batch_size: int = 500):
        self.engine_factory = engine_factory
        self.bootstrap = bootstrap
        self.interval_s = interval_s
        self.batch_size = batch_size
        self.producer = None

    def _claim(self):
        """A connection holding the relay lock in an open transaction, or None (no event, or another relay)."""
        from sqlalchemy import text

        conn = self.engine_factory().connect()
        try:
            pending = conn.execute(text("SELECT count(*) FROM outbox WHERE published_at IS NULL")).scalar()
            if OUTBOX_PENDING is not None:
                OUTBOX_PENDING.set(pending)
            if pending and conn.execute(text(self.LOCK)).scalar():
                return conn
            conn.rollback()
        except Exception:
            conn.close()
            raise
        conn.close()
        return None

    def _fetch(self, conn) -> list[tuple[int, str, str, str]]:
        from sqlalchemy import text

        rows = conn.execute(
            text("SELECT id, topic, key, value::text FROM outbox WHERE published_at IS NULL ORDER BY id LIMIT :n"),
            {"n": self.batch_size},
        )
        return [tuple(r) for r in rows]

    def _mark(self, conn, ids: list[int]) -> None:
        from sqlalchemy import text

        conn.execute(text("UPDATE outbox SET published_at = now() WHERE id = ANY(:ids)"), {"ids": ids})
        conn.commit()  # also releases the lock

    async def publish_once(self) -> int:
        """Send one batch; returns how many events were published (0 if another relay holds the lock)."""
        conn = await asyncio.to_thread(self._claim)
        if conn is None:
            return 0
        try:
            rows = await asyncio.to_thread(self._fetch, conn)
            if rows:
                if self.producer is None:
                    await self._connect()
                futures = [
                    await self.producer.send(topic, value.encode(), key=key.encode()) for _, topic, key, value in rows
                ]
                await asyncio.gather(*futures)  # every event acknowledged by Kafka before it is marked
                await asyncio.to_thread(self._mark, conn, [row[0] for row in rows])
            return len(rows)
        finally:
            await asyncio.to_thread(conn.close)  # rolls back (and unlocks) if the round failed

    async def _connect(self) -> None:
        from aiokafka import AIOKafkaProducer

        producer = AIOKafkaProducer(bootstrap_servers=self.bootstrap, acks="all", linger_ms=5)
        await producer.start()
        self.producer = producer
        log.info("outbox relay connected to kafka %s", self.bootstrap)

    async def run(self) -> None:
        while True:
            try:
                if not await self.publish_once():
                    await asyncio.sleep(self.interval_s)
            except asyncio.CancelledError:
                break
            except Exception as exc:  # Kafka or the database down: keep the rows, retry later
                log.warning("outbox relay: %s: %s, retry in 5 s", type(exc).__name__, exc)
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


def background(*jobs):
    """FastAPI lifespan running each job (a coroutine function) as a task while the app is up."""

    @asynccontextmanager
    async def lifespan(app):
        tasks = [asyncio.create_task(job()) for job in jobs]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    return lifespan
