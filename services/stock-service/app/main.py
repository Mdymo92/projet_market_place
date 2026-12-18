"""Service stock : entrepôts, niveaux de stock et réservations utilisées par le Saga de commande.

Contrat : contracts/openapi/stock.yaml (schéma inventory dans PostgreSQL)
"""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.database import get_engine
from app.core.events import OutboxRelay, background
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers import stock, warehouses

settings = get_settings()
# le relais outbox publie les événements de ce service dans Kafka (app/core/events.py)
app = FastAPI(
    title="Market Stock API",
    version="1.0.0",
    lifespan=background(OutboxRelay(get_engine, settings.kafka_bootstrap).run),
)
setup_observability(app, "stock-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(warehouses.router)
app.include_router(stock.router)
