"""Stock service: warehouses, stock levels and reservations used by the order Saga.

Contract: contracts/openapi/stock.yaml (schema inventory in PostgreSQL)
"""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers import stock, warehouses

settings = get_settings()
app = FastAPI(title="Market Stock API", version="1.0.0")
setup_observability(app, "stock-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(warehouses.router)
app.include_router(stock.router)
