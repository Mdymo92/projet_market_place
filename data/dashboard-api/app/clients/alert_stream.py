"""Live alerts for the Server-Sent Events route: a Kafka consumer on topic `alerts` (contracts/events/alert.json).

Each SSE client gets its own consumer, without a consumer group, starting at the latest offset: it only sees
alerts raised after it connected (the history is GET /v1/dashboard/alerts).
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from app.core.config import get_settings

log = logging.getLogger("alert_stream")
RECONNECT_S = 5.0


def to_alert(message: dict) -> dict:
    """Kafka alert event -> the Alert of the dashboard contract."""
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
        """Never ends on a Kafka error: it reconnects every 5 s (the browser keeps its keep-alives meanwhile)."""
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
                        continue  # a message that is not an alert event is skipped, the stream goes on
            except KafkaError as exc:
                log.warning("alert stream: kafka unavailable (%s), retry in %.0f s", exc, RECONNECT_S)
            finally:
                await consumer.stop()
            await asyncio.sleep(RECONNECT_S)
