"""Réglages du service catalogue, lus dans les variables d'environnement."""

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
    auth_url: str = "http://auth-service:8000"  # token service_account pour les deux appels ci-dessous
    catalog_service_client_id: str = "catalog-service"
    catalog_service_api_key: str = ""  # CATALOG_SERVICE_API_KEY dans .env, compte créé par make seed
    stock_url: str = "http://stock-service:8000"  # créer les lignes de stock d'un nouveau produit
    orders_url: str = "http://orders-service:8000"  # le produit a-t-il été commandé ? (archiver au lieu de supprimer)
    http_timeout_s: float = 2.0
    # un nouveau produit reçoit une ligne de stock vide dans chaque entrepôt (les 3 du seed du stock). Le compte de
    # service
    # peut écrire le stock mais pas lister les entrepôts (stock:read est réservé au personnel dans le sujet), d'où un
    # réglage.
    new_product_warehouse_ids: list[int] = [1, 2, 3]
    outbox_interval_s: float = 0.5  # à quelle fréquence le relais cherche des événements product_updated à envoyer


@lru_cache
def get_settings() -> Settings:
    return Settings()
