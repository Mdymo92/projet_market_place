"""Service auth (bonus) : login, refresh, tokens des comptes de service, utilisateurs et rôles.

Contrat : contracts/openapi/auth.yaml
"""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers import admin, auth

settings = get_settings()
app = FastAPI(title="Market Auth API", version="1.0.0")
setup_observability(app, "auth-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
app.include_router(auth.router)
app.include_router(admin.router)
