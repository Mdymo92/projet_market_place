"""Réglages du service paiement, lus dans les variables d'environnement."""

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
    max_amount_cents: int = 20_000  # sujet : refusé au-dessus de 200 EUR


@lru_cache
def get_settings() -> Settings:
    return Settings()
