"""Réglages du service commandes, lus dans les variables d'environnement (.env via docker compose)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    jwt_secret: str
    jwt_issuer: str = "market-auth"
    jwt_ttl_minutes: int = 15
    database_url: str
    log_format: str = "json"
    otel_exporter_otlp_endpoint: str | None = None
    kafka_bootstrap: str = "kafka:9092"

    # autres services (toujours appelés via app/clients, avec résilience)
    auth_url: str = "http://auth-service:8000"
    catalog_url: str = "http://catalog-service:8000"
    stock_url: str = "http://stock-service:8000"
    payment_url: str = "http://payment-service:8000"
    http_timeout_s: float = 2.0
    orders_service_client_id: str = "orders-service"
    orders_service_api_key: str = ""

    # Reprise des Sagas : une commande pending plus ancienne que ceci est reprise par la tâche de fond
    saga_resume_after_s: int = 15
    saga_recovery_every_s: float = 5.0

    # nom de cette instance (orders-1, orders-2 : deux tournent derrière Kong), envoyé dans l'en-tête X-Instance
    instance_id: str = "orders"


@lru_cache
def get_settings() -> Settings:
    return Settings()
