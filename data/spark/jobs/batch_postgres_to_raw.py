"""Batch Spark : tables métier PostgreSQL -> tables Delta dans la zone raw du lake (volet 2).

- lit avec le rôle en lecture seule analytics_reader (ADR-003) : orders, inventory et payments, jamais auth
- garde chaque ligne et colonne telles que lues (règle de la zone raw : rien de modifié, rien de supprimé)
- ajout seulement : chaque lancement ajoute un snapshot complet, marqué avec son batch_id et l'heure d'extraction,
  partitionné par ingest_date. staging garde le dernier snapshot du jour.
- écrit une ligne par table dans raw/postgres/_runs (lignes lues, durée) : le catalogue de données la lit

Lancement : make lake-extract   (docker compose run du service spark-batch)
"""

import os
import sys
import time
import uuid
from datetime import datetime, timezone

# (schéma, table) : ce dont le lake a besoin pour les KPI, l'onglet logistique et l'analyse du Saga.
# Laissés de côté exprès : orders.idempotency_keys (cache technique de rejeu) et tout le schéma auth.
TABLES = [
    ("orders", "customers"),
    ("orders", "orders"),  # partitionnée par mois : lire la table parente lit toutes les partitions
    ("orders", "order_items"),
    ("orders", "saga_log"),
    ("inventory", "warehouses"),
    ("inventory", "stock"),
    ("inventory", "reservations"),
    ("payments", "payments"),
]
READABLE_SCHEMAS = {"orders", "inventory", "payments"}  # ce qui est accordé à analytics_reader (01_schemas.sql)
RAW_ROOT = "s3a://raw/postgres"
RUNS_PATH = f"{RAW_ROOT}/_runs"


def raw_path(schema: str, table: str) -> str:
    return f"{RAW_ROOT}/{schema}/{table}"


def jdbc_options(env: dict | None = None) -> dict:
    """Connexion du rôle en lecture seule. Le mot de passe vient seulement de l'environnement (.env)."""
    env = os.environ if env is None else env
    password = env.get("ANALYTICS_DB_PASSWORD")
    if not password:
        raise SystemExit("ANALYTICS_DB_PASSWORD is not set (see .env)")
    host = env.get("POSTGRES_HOST", "postgres")
    port = env.get("POSTGRES_PORT", "5432")
    database = env.get("POSTGRES_DB", "market")
    return {
        "url": f"jdbc:postgresql://{host}:{port}/{database}",
        "user": "analytics_reader",
        "password": password,
        "driver": "org.postgresql.Driver",
        "fetchsize": "5000",  # lire les lignes en flux au lieu de charger toute une table dans le driver
    }


def summary_line(schema: str, table: str, rows: int, seconds: float) -> str:
    return f"extracted {schema}.{table}: {rows} rows in {seconds:.1f}s"


def main() -> None:
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F

    spark = SparkSession.builder.appName("batch_postgres_to_raw").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    options = jdbc_options()
    batch_id = str(uuid.uuid4())
    # timezone.utc : l'image Spark tourne sous Python 3.10 (constante UTC seulement à partir de 3.11)
    extracted_at = datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: UP017 (stored as UTC)
    runs = []
    failed = []

    for schema, table in TABLES:
        start = time.monotonic()
        try:
            df = spark.read.format("jdbc").options(**options, dbtable=f"{schema}.{table}").load()
            df = (
                df.withColumn("_batch_id", F.lit(batch_id))
                .withColumn("_extracted_at", F.lit(extracted_at).cast("timestamp"))
                .withColumn("_source", F.lit(f"postgres:{schema}.{table}"))
                .withColumn("ingest_date", F.to_date("_extracted_at"))
            )
            df.write.format("delta").mode("append").partitionBy("ingest_date").save(raw_path(schema, table))
            # compter ce qui a été écrit dans ce batch, depuis le lake lui-même
            rows = (
                spark.read.format("delta").load(raw_path(schema, table)).where(F.col("_batch_id") == batch_id).count()
            )
            status = "ok"
        except Exception as exc:  # une table en échec ne doit pas cacher les autres : la signaler, sortir en 1 à la fin
            rows, status = 0, f"failed: {type(exc).__name__}: {str(exc)[:300]}"
            failed.append(f"{schema}.{table}")
        seconds = time.monotonic() - start
        print(
            summary_line(schema, table, rows, seconds) if status == "ok" else f"{schema}.{table} {status}", flush=True
        )
        runs.append((batch_id, extracted_at, schema, table, rows, round(seconds, 2), status))

    spark.createDataFrame(
        runs,
        "batch_id string, extracted_at timestamp, schema string, table string, "
        "rows long, seconds double, status string",
    ).write.format("delta").mode("append").save(RUNS_PATH)

    print(f"batch {batch_id}: {len(TABLES) - len(failed)}/{len(TABLES)} tables extracted", flush=True)
    spark.stop()
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
