"""Orders service: orders and the Saga (price -> reserve stock -> pay -> confirm or release).

Contract: contracts/openapi/orders.yaml. Two background tasks run while the service is up:
the outbox relay (order events to Kafka) and the recovery of Sagas stopped by a dependency down.
Two instances run behind Kong (docs/haute-disponibilite.md); both tasks are safe with several instances.
"""

import asyncio
import logging

from fastapi import FastAPI, Request

from app.core.config import get_settings
from app.core.database import get_engine, get_sessionmaker
from app.core.events import OutboxRelay, background
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.repositories.order_repository import OrderRepository
from app.routers import orders
from app.services.order_service import default_clients, recover_stuck_orders

settings = get_settings()
log = logging.getLogger("saga")


async def saga_recovery() -> None:
    while True:
        await asyncio.sleep(settings.saga_recovery_every_s)
        try:
            with get_sessionmaker()() as session:
                await recover_stuck_orders(OrderRepository(session), default_clients(), settings.saga_resume_after_s)
        except Exception as exc:  # the database itself is down: try again at the next round
            log.warning("saga recovery: %s: %s", type(exc).__name__, exc)


app = FastAPI(
    title="Market Orders API",
    version="1.0.0",
    lifespan=background(OutboxRelay(get_engine, settings.kafka_bootstrap).run, saga_recovery),
)
setup_observability(app, "orders-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(orders.router)


@app.middleware("http")
async def instance_header(request: Request, call_next):
    """Which instance answered: shows Kong spreading the calls, and the failover (ci/load/failover.js)."""
    response = await call_next(request)
    response.headers["X-Instance"] = settings.instance_id
    return response
