"""Dashboard API : données des onglets 1 (Vue d'ensemble), 4 (Logistique) et 5 (Observabilité).

Lit seulement : la zone consumption du lake, l'API du service stock (jamais ses tables) et Prometheus.
Contrat : contracts/openapi/dashboard.yaml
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
# latences du pipeline de streaming (lues dans le lake) sur /metrics, avec le même cache du lake que les routes
REGISTRY.register(PipelineCollector(dashboard.shared_lake()))
