"""Catalog service: GraphQL over MongoDB (contract first: contracts/graphql/schema.graphql)."""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.routers.graphql import graphql_app

settings = get_settings()
app = FastAPI(title="Market Catalog GraphQL", version="1.0.0")
setup_observability(app, "catalog-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
# a route, not a mount: a mount would redirect /graphql to /graphql/ with the internal host name behind Kong
app.add_route("/graphql", graphql_app, methods=["GET", "POST"])
