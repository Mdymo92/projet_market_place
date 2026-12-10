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
    auth_url: str = "http://auth-service:8000"  # service_account token for the two calls below
    catalog_service_client_id: str = "catalog-service"
    catalog_service_api_key: str = ""  # CATALOG_SERVICE_API_KEY in .env, account made by make seed
    stock_url: str = "http://stock-service:8000"  # create stock lines for a new product
    orders_url: str = "http://orders-service:8000"  # was the product ordered? (archive instead of delete)
    http_timeout_s: float = 2.0
    # a new product gets an empty stock line in each warehouse (the 3 of the stock seed). The service account
    # may write stock but not list warehouses (stock:read is staff only in the brief), hence a setting.
    new_product_warehouse_ids: list[int] = [1, 2, 3]
    outbox_interval_s: float = 0.5  # how often the relay looks for product_updated events to send


@lru_cache
def get_settings() -> Settings:
    return Settings()
