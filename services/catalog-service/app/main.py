"""Catalog service: GraphQL over MongoDB (contract first: contracts/graphql/schema.graphql)."""

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.events import background
from app.core.mongo import get_database
from app.core.observability import setup_observability
from app.exceptions.handlers import register_exception_handlers
from app.repositories.product_repository import ProductRepository
from app.routers.graphql import graphql_app
from app.services.event_relay import MongoOutboxRelay

settings = get_settings()
relay = MongoOutboxRelay(
    lambda: ProductRepository(get_database()), settings.kafka_bootstrap, settings.outbox_interval_s
)
# background task while the app is up: product_updated events from MongoDB to Kafka
app = FastAPI(title="Market Catalog GraphQL", version="1.0.0", lifespan=background(relay.run))
setup_observability(app, "catalog-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
# a route, not a mount: a mount would redirect /graphql to /graphql/ with the internal host name behind Kong
app.add_route("/graphql", graphql_app, methods=["GET", "POST"])
