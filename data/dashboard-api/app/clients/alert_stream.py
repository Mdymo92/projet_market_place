"""Live alerts for the Server-Sent Events route: a Kafka consumer on topic `alerts` (contracts/events/alert.json).

Each SSE client gets its own consumer, without a consumer group, starting at the latest offset: it only sees
alerts raised after it connected (the history is GET /v1/dashboard/alerts).
"""

import json
from collections.abc import AsyncIterator

from app.core.config import get_settings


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
        from aiokafka import AIOKafkaConsumer

        consumer = AIOKafkaConsumer("alerts", bootstrap_servers=self.bootstrap, auto_offset_reset="latest")
        await consumer.start()
        try:
            async for record in consumer:
                try:
                    yield to_alert(json.loads(record.value))
                except (ValueError, KeyError, TypeError):
                    continue  # a message that is not an alert event is skipped, the stream goes on
        finally:
            await consumer.stop()
