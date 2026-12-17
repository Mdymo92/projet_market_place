"""Réglages du service auth, lus dans les variables d'environnement."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    jwt_secret: str
    jwt_issuer: str = "market-auth"
    jwt_ttl_minutes: int = 15
    refresh_ttl_days: int = 7
    database_url: str
    log_format: str = "json"
    otel_exporter_otlp_endpoint: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
