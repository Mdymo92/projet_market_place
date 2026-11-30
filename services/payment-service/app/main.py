"""Payment service (simulated). Contract: contracts/openapi/payment.yaml"""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers import payments

settings = get_settings()
app = FastAPI(title="Market Payment API", version="1.0.0")
setup_observability(app, "payment-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(payments.router)
