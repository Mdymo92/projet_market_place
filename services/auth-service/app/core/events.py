"""Événements Kafka via une outbox transactionnelle (services commandes, stock et paiement).

Pourquoi une outbox : le changement métier (une commande payée, une ligne de stock décrémentée, un paiement
enregistré) et son
événement ne doivent jamais être en désaccord. Un service écrit l'événement dans sa propre table `outbox`, dans la
MÊME transaction
de base que le changement ; une tâche de fond (OutboxRelay) publie ensuite les lignes dans Kafka et les marque
publiées. Si Kafka est tombé, les requêtes réussissent quand même et les événements attendent dans la table : ils
partent dès que
Kafka revient. La livraison est at least once (un crash entre l'envoi et le marquage renvoie une ligne) : chaque
événement porte un `event_id` et les consommateurs ignorent un id qu'ils connaissent déjà.

    add_event(session, "orders", order_id, new_event("order_paid", "orders", payload))   # avant le commit
    app = FastAPI(lifespan=background(OutboxRelay(get_engine, settings.kafka_bootstrap).run))       # main.py

La table `outbox` est créée par la migration Alembic de chaque service (nom non qualifié : le rôle du service a
son propre schéma en premier dans son search_path). Les imports sont paresseux : les services sans outbox portent ce
fichier
(il fait partie du kit) sans avoir besoin de SQLAlchemy ni d'aiokafka.
"""

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

log = logging.getLogger("events")

try:  # jauge lue par Prometheus (/metrics) : événements en attente de Kafka
    from prometheus_client import Gauge

    OUTBOX_PENDING = Gauge("outbox_pending_events", "Events written in the outbox and not yet published to Kafka")
except ImportError:  # pragma: no cover
    OUTBOX_PENDING = None


def new_event(event_type: str, producer: str, payload: dict) -> dict:
    """L'enveloppe que demande chaque contrat de contracts/events/."""
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": producer,
        "payload": payload,
    }


def add_event(session, topic: str, key, event: dict) -> None:
    """Écrit l'événement dans l'outbox, dans la transaction de l'appelant (c'est l'appelant qui committe)."""
    from sqlalchemy import text

    session.execute(
        text("INSERT INTO outbox (event_id, topic, key, value) VALUES (:id, :topic, :key, CAST(:value AS jsonb))"),
        {"id": event["event_id"], "topic": topic, "key": str(key), "value": json.dumps(event)},
    )


class OutboxRelay:
    """Publie l'outbox dans Kafka, les plus anciens d'abord (garde l'ordre des événements d'une même clé).

    Plusieurs instances d'un service peuvent tourner (orders-service en a deux derrière Kong) : chacune lance un
    relais, mais
    un seul publie à la fois. Un tour prend un verrou consultatif PostgreSQL pour sa transaction
    (pg_try_advisory_xact_lock) ; un relais qui ne l'obtient pas saute le tour. Deux relais lisant les mêmes
    lignes enverraient chaque événement deux fois et pourraient mélanger les événements d'une commande. Si
    l'instance qui tient
    le verrou meurt, PostgreSQL termine sa transaction et le verrou avec : l'autre relais prend la suite à son
    prochain tour, et les lignes envoyées mais pas encore marquées sont renvoyées (at least once, dédoublonnées sur
    event_id).
    """

    # un verrou par schéma : les relais orders, inventory et payments ne s'attendent jamais entre eux
    LOCK = "SELECT pg_try_advisory_xact_lock(hashtext(current_schema() || '.outbox_relay'))"

    def __init__(self, engine_factory, bootstrap: str, interval_s: float = 0.5, batch_size: int = 500):
        self.engine_factory = engine_factory
        self.bootstrap = bootstrap
        self.interval_s = interval_s
        self.batch_size = batch_size
        self.producer = None

    def _claim(self):
        """Une connexion qui tient le verrou du relais dans une transaction ouverte, ou None (aucun événement, ou un
        autre relais)."""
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
        conn.commit()  # libère aussi le verrou

    async def publish_once(self) -> int:
        """Envoie un lot ; renvoie le nombre d'événements publiés (0 si un autre relais tient le verrou)."""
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
                await asyncio.gather(*futures)  # chaque événement est acquitté par Kafka avant d'être marqué
                await asyncio.to_thread(self._mark, conn, [row[0] for row in rows])
            return len(rows)
        finally:
            await asyncio.to_thread(conn.close)  # annule (et déverrouille) si le tour a échoué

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
            except Exception as exc:  # Kafka ou la base tombé : garder les lignes, réessayer plus tard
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
    """Lifespan FastAPI qui lance chaque job (une fonction coroutine) comme une tâche tant que l'application tourne."""

    @asynccontextmanager
    async def lifespan(app):
        tasks = [asyncio.create_task(job()) for job in jobs]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    return lifespan
