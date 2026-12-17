"""Service catalogue : GraphQL sur MongoDB (contrat d'abord : contracts/graphql/schema.graphql)."""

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
# tâche de fond tant que l'application tourne : événements product_updated de MongoDB vers Kafka
app = FastAPI(title="Market Catalog GraphQL", version="1.0.0", lifespan=background(relay.run))
setup_observability(app, "catalog-service", settings.log_format, settings.otel_exporter_otlp_endpoint)
register_exception_handlers(app)
# une route, pas un mount : un mount redirigerait /graphql vers /graphql/ avec le nom d'hôte interne derrière Kong
app.add_route("/graphql", graphql_app, methods=["GET", "POST"])
