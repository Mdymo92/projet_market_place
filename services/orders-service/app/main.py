"""Orders service: orders and the Saga (price -> reserve stock -> pay -> confirm or release).

Contract: contracts/openapi/orders.yaml
"""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers import orders

settings = get_settings()
app = FastAPI(title="Market Orders API", version="1.0.0")
setup_observability(app, "orders-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(orders.router)
