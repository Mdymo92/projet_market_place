"""Dashboard API: data of tabs 1 (Vue d'ensemble), 4 (Logistique) and 5 (Observabilite).

Reads only: the lake consumption zone, the stock service API (never its tables) and Prometheus.
Contract: contracts/openapi/dashboard.yaml
"""

from fastapi import FastAPI
from prometheus_client import REGISTRY

from app.core.config import get_settings
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers import dashboard
from app.services.pipeline_metrics import PipelineCollector

settings = get_settings()
app = FastAPI(title="Market Dashboard API", version="1.0.0")
setup_observability(app, "dashboard-api", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(dashboard.router)
# streaming pipeline latencies (read from the lake) on /metrics, with the same lake cache as the routes
REGISTRY.register(PipelineCollector(dashboard.shared_lake()))
