"""Settings of the catalog service, read from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    jwt_secret: str
    jwt_issuer: str = "market-auth"
    jwt_ttl_minutes: int = 15
    mongo_url: str
    mongo_database: str = "market"
    log_format: str = "json"
    otel_exporter_otlp_endpoint: str | None = None
    kafka_bootstrap: str = "kafka:9092"
    stock_url: str = "http://stock-service:8000"  # create stock lines for a new product
    orders_url: str = "http://orders-service:8000"  # was the product ordered? (archive instead of delete)
    http_timeout_s: float = 2.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
