"""Spark batch: PostgreSQL business tables -> Delta tables in the lake raw zone (volet 2).

- reads with the read-only role analytics_reader (ADR-003): orders, inventory and payments, never auth
- keeps every row and column as read (raw zone rule: nothing changed, nothing deleted)
- append only: each run adds a full snapshot, tagged with its batch_id and extraction time,
  partitioned by ingest_date. staging keeps the latest snapshot of the day.
- writes one line per table in raw/postgres/_runs (rows read, duration): the data catalog reads it

Run: make lake-extract   (docker compose run of the spark-batch service)
"""

import os
import sys
import time
import uuid
from datetime import datetime, timezone

# (schema, table): what the lake needs for the KPIs, the logistics tab and the Saga analysis.
# Left out on purpose: orders.idempotency_keys (technical replay cache) and the whole auth schema.
TABLES = [
    ("orders", "customers"),
    ("orders", "orders"),  # partitioned by month: reading the parent table reads every partition
    ("orders", "order_items"),
    ("orders", "saga_log"),
    ("inventory", "warehouses"),
    ("inventory", "stock"),
    ("inventory", "reservations"),
    ("payments", "payments"),
]
READABLE_SCHEMAS = {"orders", "inventory", "payments"}  # what analytics_reader is granted (01_schemas.sql)
RAW_ROOT = "s3a://raw/postgres"
RUNS_PATH = f"{RAW_ROOT}/_runs"


def raw_path(schema: str, table: str) -> str:
    return f"{RAW_ROOT}/{schema}/{table}"


def jdbc_options(env: dict | None = None) -> dict:
    """Connection of the read-only role. The password only comes from the environment (.env)."""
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
        "fetchsize": "5000",  # stream rows instead of loading a whole table in the driver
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
    # timezone.utc: the Spark image runs Python 3.10 (UTC constant only from 3.11)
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
            # count what was written in this batch, from the lake itself
            rows = (
                spark.read.format("delta").load(raw_path(schema, table)).where(F.col("_batch_id") == batch_id).count()
            )
            status = "ok"
        except Exception as exc:  # one table failing must not hide the others: report it, exit 1 at the end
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
