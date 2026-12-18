"""Affiche les colonnes de chaque table du lake, pour comparer avec le catalogue de données (data/lake/catalogue).

Tourne dans le conteneur dashboard-api, qui a deltalake et les clés MinIO :
  docker compose exec -T dashboard-api python - < data/lake/tools/lake_schemas.py
PowerShell :
  Get-Content data/lake/tools/lake_schemas.py | docker compose exec -T dashboard-api python -
"""

from deltalake import DeltaTable

from app.core.config import get_settings

PG = [
    "orders/customers",
    "orders/orders",
    "orders/order_items",
    "orders/saga_log",
    "inventory/warehouses",
    "inventory/stock",
    "inventory/reservations",
    "payments/payments",
]
TOPICS = ["clicks", "orders", "payments", "inventory", "shipments", "product_updated"]
CONSUMPTION = [
    "kpis_daily",
    "orders_hourly",
    "warehouse_fill_daily",
    "top_products_daily",
    "sales_by_category_daily",
    "product_similarity",
    "realtime_kpis",
    "alerts",
]
TABLES = [
    "raw/events",
    *[f"raw/postgres/{t}" for t in PG],
    "raw/postgres/_runs",
    "raw/mongo/catalog",
    "raw/mongo/_runs",
    *[f"{zone}/events/{t}" for zone in ("staging", "quarantine") for t in TOPICS],
    *[f"{zone}/postgres/{t}" for zone in ("staging", "quarantine") for t in PG],
    *[f"{zone}/mongo/catalog" for zone in ("staging", "quarantine")],
    "staging/_runs",
    *[f"curated/{t}" for t in ("orders", "order_lines", "stock_daily", "sessions", "shipments", "products")],
    *[f"consumption/{t}" for t in CONSUMPTION],
]

s = get_settings()
options = {
    "AWS_ENDPOINT_URL": s.s3_endpoint,
    "AWS_ACCESS_KEY_ID": s.s3_access_key,
    "AWS_SECRET_ACCESS_KEY": s.s3_secret_key,
    "AWS_REGION": "us-east-1",
    "AWS_ALLOW_HTTP": "true",
}
found = 0
for path in TABLES:
    try:
        table = DeltaTable(f"s3://{path}", storage_options=options)
    except Exception:  # pas encore écrite (topic vide, aucune ligne rejetée, lake jamais lancé)
        print(f"{path}: missing")
        continue
    found += 1
    columns = ", ".join(f"{f.name} {f.type.type if hasattr(f.type, 'type') else f.type}" for f in table.schema().fields)
    print(f"{path} [partition: {', '.join(table.metadata().partition_columns) or '-'}]: {columns}")
print(f"{found}/{len(TABLES)} tables found")
