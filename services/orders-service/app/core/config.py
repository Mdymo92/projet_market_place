"""Settings of the orders service, read from environment variables (.env through docker compose)."""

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

    # other services (always called through app/clients, with resilience)
    auth_url: str = "http://auth-service:8000"
    catalog_url: str = "http://catalog-service:8000"
    stock_url: str = "http://stock-service:8000"
    payment_url: str = "http://payment-service:8000"
    http_timeout_s: float = 2.0
    orders_service_client_id: str = "orders-service"
    orders_service_api_key: str = ""

    # Saga recovery: a pending order older than this is resumed by the background task
    saga_resume_after_s: int = 15
    saga_recovery_every_s: float = 5.0

    # name of this instance (orders-1, orders-2: two run behind Kong), sent in the X-Instance header
    instance_id: str = "orders"


@lru_cache
def get_settings() -> Settings:
    return Settings()
