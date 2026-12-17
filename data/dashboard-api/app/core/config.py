"""Réglages de la dashboard API, lus dans les variables d'environnement."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    jwt_secret: str
    jwt_issuer: str = "market-auth"
    jwt_ttl_minutes: int = 15
    log_format: str = "json"
    otel_exporter_otlp_endpoint: str | None = None
    kafka_bootstrap: str = "kafka:9092"
    stock_url: str = "http://stock-service:8000"
    catalog_url: str = "http://catalog-service:8000"
    prometheus_url: str = "http://prometheus:9090"
    s3_endpoint: str = "http://minio:9000"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    lake_consumption_uri: str = "s3://consumption"
    lake_tz: str = "Europe/Paris"  # même jour français que les jobs du lake (LAKE_TZ)
    # services dont la santé est montrée dans l'onglet 5 (labels `instance` de Prometheus)
    services: list[str] = [
        "auth-service:8000",
        "orders-service:8000",
        "orders-service-2:8000",  # deuxième instance (haute disponibilité)
        "stock-service:8000",
        "payment-service:8000",
        "catalog-service:8000",
        "dashboard-api:8000",
    ]
    http_timeout_s: float = 2.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
