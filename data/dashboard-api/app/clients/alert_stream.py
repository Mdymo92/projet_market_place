"""Alertes en direct pour la route Server-Sent Events : un consumer Kafka sur le topic `alerts`
(contracts/events/alert.json).

Chaque client SSE a son propre consumer, sans consumer group, qui part du dernier offset : il ne voit que
les alertes levées après sa connexion (l'historique est GET /v1/dashboard/alerts).
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from app.core.config import get_settings

log = logging.getLogger("alert_stream")
RECONNECT_S = 5.0


def to_alert(message: dict) -> dict:
    """Événement d'alerte Kafka -> l'Alert du contrat du dashboard."""
    payload = message["payload"]
    return {
        "alert_id": payload["alert_id"],
        "type": message["event_type"],
        "severity": payload["severity"],
        "message": payload["message"],
        "at": message["occurred_at"],
        "window_start": payload.get("window_start"),
        "window_end": payload.get("window_end"),
        "context": payload.get("context") or None,
    }


class AlertStream:
    def __init__(self, bootstrap: str | None = None):
        self.bootstrap = bootstrap or get_settings().kafka_bootstrap

    async def alerts(self) -> AsyncIterator[dict]:
        """Ne s'arrête jamais sur une erreur Kafka : se reconnecte toutes les 5 s (le navigateur garde ses keep-alives
        pendant ce temps)."""
        from aiokafka import AIOKafkaConsumer
        from aiokafka.errors import KafkaError

        while True:
            consumer = AIOKafkaConsumer("alerts", bootstrap_servers=self.bootstrap, auto_offset_reset="latest")
            try:
                await consumer.start()
                async for record in consumer:
                    try:
                        yield to_alert(json.loads(record.value))
                    except (ValueError, KeyError, TypeError):
                        continue  # un message qui n'est pas un événement d'alerte est ignoré, le flux continue
            except KafkaError as exc:
                log.warning("alert stream: kafka unavailable (%s), retry in %.0f s", exc, RECONNECT_S)
            finally:
                await consumer.stop()
            await asyncio.sleep(RECONNECT_S)
