"""Spark batch: lake raw zone -> staging zone, bad rows -> quarantine (volet 2).

Events (raw/events, written by kafka_to_raw):
  - JSON parsed with the schema of its contract (contracts/events/*.json): contract first, no schema written here
  - checks from the contract: event_id, event_type in the enum, occurred_at a date-time, required fields,
    enums and minimums of the payload; plus a few business rules (amounts >= 0)
  - deduplicated on event_id (Kafka delivers at least once), also across runs (Delta MERGE)
  - staging/events/<topic>, partitioned by event_date
PostgreSQL extracts (raw/postgres, written by batch_postgres_to_raw):
  - latest snapshot of each day only, checks on keys, amounts and quantities
  - customer email replaced by email_hash = SHA-256(salt + normalised email), name dropped (RGPD)
  - staging/postgres/<schema>/<table>, partitioned by snapshot_date
MongoDB catalog (raw/mongo/catalog, written by batch_mongo_to_raw):
  - latest snapshot of each day; each document parsed with the fields of the collection validator
    (services/catalog-service/mongo/01_catalog.js); the free `attributes` stay as JSON text and the
    ones the analyses need become typed columns (brand, connection, weight, DPI, ...)
  - checks from the validator (product_id, name, category, price, status, unique product_id)
    plus the typed attributes (a weight or a DPI, when present, is a positive number)
  - staging/mongo/catalog, partitioned by snapshot_date
Rows that fail a check go to quarantine/... with the list of failed checks, nothing is silently dropped.
Every run writes its counts (read, valid, quarantined, duplicates, written) and the time each dataset took
to staging/_runs: the base of the quality report (data/lake/tools/lake_quality.py, docs/qualite-donnees.md)
and of the throughput indicator of docs/performance.md.

Run: make lake-staging   (optional: --since YYYY-MM-DD, default: the last 2 days of raw)
The transform functions take and return DataFrames: data/spark/tests runs them on a local Spark.
"""

import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RAW = "s3a://raw"
STAGING = "s3a://staging"
QUARANTINE = "s3a://quarantine"
RUNS_PATH = f"{STAGING}/_runs"

# Kafka topic -> event contract (contracts/events/<name>.json)
TOPIC_CONTRACTS = {
    "clicks": "click",
    "orders": "order",
    "payments": "payment",
    "inventory": "stock_changed",
    "shipments": "shipment",
    "product_updated": "product_updated",
}
# business rules the JSON schemas do not state, as Spark SQL conditions that must hold
EVENT_RULES = {
    "orders": {"negative_total": "total_cents >= 0"},
    "payments": {"negative_amount": "amount_cents >= 0"},
    "product_updated": {"negative_price": "price_cents IS NULL OR price_cents >= 0"},
}

# PostgreSQL tables: key (unique in a snapshot) and checks; customers also get their PII hashed
TABLE_RULES = {
    ("orders", "customers"): {"key": ["id"], "checks": {"missing_email": "email IS NOT NULL"}},
    ("orders", "orders"): {
        "key": ["id"],
        "checks": {"missing_customer": "customer_id IS NOT NULL", "negative_total": "total_cents >= 0"},
    },
    ("orders", "order_items"): {
        "key": ["id"],
        "checks": {"quantity_not_positive": "quantity > 0", "negative_price": "unit_price_cents >= 0"},
    },
    ("orders", "saga_log"): {"key": ["id"], "checks": {"missing_order": "order_id IS NOT NULL"}},
    ("inventory", "warehouses"): {"key": ["id"], "checks": {"capacity_not_positive": "capacity_units > 0"}},
    ("inventory", "stock"): {"key": ["product_id", "warehouse_id"], "checks": {"negative_quantity": "quantity >= 0"}},
    ("inventory", "reservations"): {"key": ["id"], "checks": {"quantity_not_positive": "quantity > 0"}},
    ("payments", "payments"): {"key": ["id"], "checks": {"negative_amount": "amount_cents >= 0"}},
}
PII_COLUMNS = {("orders", "customers"): {"hash": "email", "drop": ["email", "name"]}}

# MongoDB catalog: the fields of the collection validator ($jsonSchema in 01_catalog.js). `attributes` is
# read as its JSON text: its keys change from one product to the other (semi-structured).
CATALOG_SCHEMA = (
    "product_id long, name string, category string, price_cents long, status string, "
    "tags array<string>, description string, attributes string, indexed_at string"
)
CATALOG_STATUSES = ["active", "inactive"]
# attribute key in MongoDB (French, as in the shop) -> typed column of staging (name, Spark type)
CATALOG_ATTRIBUTES = {
    "marque": ("brand", "string"),
    "connexion": ("connection", "string"),
    "poids_g": ("weight_g", "double"),  # integer or decimal depending on the product
    "dpi_max": ("dpi_max", "long"),
    "polling_rate_hz": ("polling_rate_hz", "long"),
    "boutons": ("buttons", "long"),
    "capteur": ("sensor", "string"),
    "type_capteur": ("sensor_type", "string"),
    "prise_en_main": ("grips", "array<string>"),
}
# attributes that must be a positive number when the product has them
CATALOG_POSITIVE = ["weight_g", "dpi_max", "polling_rate_hz", "buttons"]


# ---------------------------------------------------------------- contracts


@dataclass
class PayloadField:
    name: str
    json_type: str  # integer, number, string, boolean, array, object
    nullable: bool
    required: bool
    enum: list | None = None
    minimum: float | None = None


@dataclass
class Contract:
    name: str
    event_types: list[str]
    fields: list[PayloadField] = field(default_factory=list)


def contracts_dir() -> Path:
    env = os.getenv("CONTRACTS_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "contracts" / "events"


def load_contract(name: str, directory: Path | None = None) -> Contract:
    schema = json.loads(((directory or contracts_dir()) / f"{name}.json").read_text(encoding="utf-8"))
    props = schema["properties"]
    event_type = props["event_type"]
    event_types = event_type.get("enum") or [event_type["const"]]
    payload = props["payload"]
    required = set(payload.get("required", []))
    fields = []
    for fname, spec in payload["properties"].items():
        types = spec.get("type", "string")
        types = types if isinstance(types, list) else [types]
        main = next((t for t in types if t != "null"), "string")
        enum = [v for v in spec["enum"] if v is not None] if "enum" in spec else None
        fields.append(PayloadField(fname, main, "null" in types, fname in required, enum, spec.get("minimum")))
    return Contract(name, event_types, fields)


def spark_type(json_type: str):
    from pyspark.sql import types as T

    return {
        "integer": T.LongType(),
        "number": T.DoubleType(),
        "boolean": T.BooleanType(),
    }.get(json_type, T.StringType())  # string, and array/object kept as their JSON text


def envelope_schema(contract: Contract):
    from pyspark.sql import types as T

    payload = T.StructType([T.StructField(f.name, spark_type(f.json_type), True) for f in contract.fields])
    return T.StructType(
        [
            T.StructField("event_id", T.StringType()),
            T.StructField("event_type", T.StringType()),
            T.StructField("occurred_at", T.StringType()),
            T.StructField("producer", T.StringType()),
            T.StructField("payload", payload),
        ]
    )


def sql_list(values: list) -> str:
    return ", ".join("'" + str(v).replace("'", "''") + "'" if isinstance(v, str) else str(v) for v in values)


def event_checks(contract: Contract, topic: str) -> dict[str, str]:
    """Check name -> Spark SQL condition that a valid row satisfies (on the parsed columns)."""
    checks = {
        # from_json gives a struct of NULLs for broken JSON, so test the text itself
        "invalid_json": "from_json(value, 'map<string,string>') IS NOT NULL",
        "missing_event_id": "event_id IS NOT NULL",
        "unknown_event_type": f"event_type IN ({sql_list(contract.event_types)})",
        "bad_occurred_at": "occurred_at IS NOT NULL",
    }
    for f in contract.fields:
        if f.required:
            checks[f"missing_{f.name}"] = f"`{f.name}` IS NOT NULL"
        if f.enum:
            checks[f"bad_{f.name}"] = f"`{f.name}` IS NULL OR `{f.name}` IN ({sql_list(f.enum)})"
        if f.minimum is not None and f.json_type in ("integer", "number"):
            checks[f"{f.name}_below_{f.minimum:g}"] = f"`{f.name}` IS NULL OR `{f.name}` >= {f.minimum}"
    checks.update(EVENT_RULES.get(topic, {}))
    return checks


# ---------------------------------------------------------------- transforms (DataFrame in, DataFrame out)


def with_reasons(df, checks: dict[str, str]):
    """Add `_reasons`: the names of the failed checks (empty array = valid). A NULL condition counts as failed."""
    from pyspark.sql import functions as F

    failed = [F.when(~F.coalesce(F.expr(cond), F.lit(False)), F.lit(name)) for name, cond in checks.items()]
    return df.withColumn("_reasons", F.filter(F.array(*failed), lambda x: x.isNotNull()))


def split_valid(df):
    from pyspark.sql import functions as F

    valid = df.where(F.size("_reasons") == 0).drop("_reasons")
    rejected = df.where(F.size("_reasons") > 0)
    return valid, rejected


def parse_events(raw_df, contract: Contract):
    """raw/events rows of one topic -> one typed column per payload field, lineage kept."""
    from pyspark.sql import functions as F

    parsed = raw_df.withColumn("_parsed", F.from_json("value", envelope_schema(contract)))
    cols = [
        F.col("_parsed"),
        F.col("_parsed.event_id").alias("event_id"),
        F.col("_parsed.event_type").alias("event_type"),
        F.to_timestamp("_parsed.occurred_at").alias("occurred_at"),
        F.col("_parsed.producer").alias("producer"),
        *[F.col(f"_parsed.payload.`{f.name}`").alias(f.name) for f in contract.fields],
        "topic",
        "kafka_partition",
        "kafka_offset",
        "kafka_ts",
        "ingested_at",
        "value",
    ]
    return parsed.select(*cols)


def dedup_events(df):
    """Kafka delivers at least once: keep the first copy of each event_id (lowest partition/offset)."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    first = Window.partitionBy("event_id").orderBy("ingested_at", "kafka_partition", "kafka_offset")
    return df.withColumn("_n", F.row_number().over(first)).where("_n = 1").drop("_n")


def stage_events(raw_df, contract: Contract, topic: str):
    """-> (staging rows, quarantine rows, duplicates dropped)."""
    from pyspark.sql import functions as F

    checked = with_reasons(parse_events(raw_df, contract), event_checks(contract, topic))
    valid, rejected = split_valid(checked)
    valid = valid.drop("_parsed", "value")
    deduped = dedup_events(valid).withColumn("event_date", F.to_date("occurred_at"))
    quarantine = rejected.select(
        "topic", "kafka_partition", "kafka_offset", "kafka_ts", "ingested_at", "value", "_reasons"
    ).withColumnRenamed("_reasons", "reasons")
    return deduped, quarantine


def latest_snapshot_per_day(df):
    """raw/postgres keeps every run; staging keeps the last snapshot of each day."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    last = F.max("_extracted_at").over(Window.partitionBy("ingest_date"))
    return df.withColumn("_last", last).where(F.col("_extracted_at") == F.col("_last")).drop("_last")


def hash_pii(df, salt: str, column: str, drop: list[str]):
    """email_hash = SHA-256(salt + lower(trim(email))): same customer, same hash; the email itself never leaves raw."""
    from pyspark.sql import functions as F

    normalised = F.lower(F.trim(F.col(column)))
    hashed = F.when(F.col(column).isNull(), None).otherwise(F.sha2(F.concat(F.lit(salt), normalised), 256))
    return df.withColumn(f"{column}_hash", hashed).drop(*drop)


def stage_table(raw_df, schema: str, table: str, salt: str | None = None):
    """-> (staging rows, quarantine rows). Duplicated keys inside one snapshot all go to quarantine."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    rules = TABLE_RULES[(schema, table)]
    snapshot = latest_snapshot_per_day(raw_df)
    key_count = F.count(F.lit(1)).over(Window.partitionBy("ingest_date", *rules["key"]))
    checks = {f"missing_{k}": f"`{k}` IS NOT NULL" for k in rules["key"]}
    checks.update(rules["checks"])
    checks["duplicate_key"] = "_key_count = 1"
    checked = with_reasons(snapshot.withColumn("_key_count", key_count), checks).drop("_key_count")
    valid, rejected = split_valid(checked)
    valid = valid.withColumnRenamed("ingest_date", "snapshot_date")
    pii = PII_COLUMNS.get((schema, table))
    if pii:
        if not salt:
            raise SystemExit("LAKE_HASH_SALT is not set (see .env): refusing to stage personal data")
        valid = hash_pii(valid, salt, pii["hash"], pii["drop"])
        rejected = hash_pii(rejected, salt, pii["hash"], pii["drop"])  # quarantine never holds the email either
    return valid, rejected.withColumnRenamed("_reasons", "reasons").withColumnRenamed("ingest_date", "snapshot_date")


def parse_catalog(raw_df):
    """raw/mongo/catalog rows -> one column per validator field, typed attributes, lineage kept."""
    from pyspark.sql import functions as F

    doc = F.from_json("document", CATALOG_SCHEMA)
    parsed = raw_df.withColumn("_doc", doc)
    cols = [F.col(f"_doc.{c.split()[0]}").alias(c.split()[0]) for c in CATALOG_SCHEMA.split(", ")]
    parsed = parsed.select(
        *cols,
        "mongo_id",
        "document",
        "_batch_id",
        "_extracted_at",
        "_source",
        "ingest_date",
    )
    for key, (column, spark_type) in CATALOG_ATTRIBUTES.items():
        raw_value = F.get_json_object("attributes", f"$.{key}")
        if spark_type.startswith("array"):
            value = F.from_json(raw_value, spark_type)
        else:
            value = raw_value.cast(spark_type)  # NULL when absent; also NULL when not a number (checked below)
        parsed = parsed.withColumn(column, value).withColumn(f"_has_{column}", raw_value.isNotNull())
    keys = F.map_keys(F.from_json("attributes", "map<string,string>"))
    return parsed.withColumn("attribute_keys", F.coalesce(F.array_sort(keys), F.array().cast("array<string>")))


def catalog_checks() -> dict[str, str]:
    checks = {
        "invalid_json": "from_json(document, 'map<string,string>') IS NOT NULL",
        "missing_product_id": "product_id IS NOT NULL",
        "product_id_below_1": "product_id >= 1",
        "missing_name": "name IS NOT NULL AND trim(name) <> ''",
        "missing_category": "category IS NOT NULL",
        "missing_price_cents": "price_cents IS NOT NULL",
        "negative_price": "price_cents >= 0",
        "bad_status": f"status IN ({sql_list(CATALOG_STATUSES)})",
    }
    for column in CATALOG_POSITIVE:
        checks[f"bad_{column}"] = f"NOT _has_{column} OR {column} > 0"
    checks["duplicate_key"] = "_key_count = 1"
    return checks


def stage_catalog(raw_df):
    """-> (staging rows, quarantine rows). Same rules as a PostgreSQL table: last snapshot of the day,
    a product_id found twice in one snapshot sends both copies to quarantine."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    snapshot = parse_catalog(latest_snapshot_per_day(raw_df))
    key_count = F.count(F.lit(1)).over(Window.partitionBy("ingest_date", "product_id"))
    checked = with_reasons(snapshot.withColumn("_key_count", key_count), catalog_checks())
    helpers = ["_key_count", *[f"_has_{c}" for c, _ in CATALOG_ATTRIBUTES.values()]]
    valid, rejected = split_valid(checked.drop(*helpers))
    valid = valid.drop("document").withColumnRenamed("ingest_date", "snapshot_date")
    quarantine = rejected.select(
        "mongo_id", "product_id", "document", "_batch_id", "_extracted_at", "ingest_date", "_reasons"
    )
    return valid, quarantine.withColumnRenamed("_reasons", "reasons").withColumnRenamed("ingest_date", "snapshot_date")


def counts(read: int, valid: int, quarantined: int, duplicates: int, written: int) -> str:
    """One dataset line of the job log; the smoke test reads 'read N, valid N, quarantined N' at its start.
    read = valid + quarantined + duplicates; written = rows actually added to staging (an event read again by the
    next run is valid again but not written twice; a snapshot replaces the copy of its day, so written = valid)."""
    return f"read {read}, valid {valid}, quarantined {quarantined}, duplicates {duplicates}, written {written}"


def timing(seconds: float, rows: int) -> str:
    """' in 1.2s (500 rows/s)': appended to each dataset line, read by the smoke test and docs/performance.md."""
    rate = rows / seconds if seconds > 0 else 0.0
    return f" in {seconds:.1f}s ({rate:.0f} rows/s)"


# ---------------------------------------------------------------- IO (Delta on MinIO)


def since_date(argv: list[str], today: date) -> date:
    if "--since" in argv:
        return date.fromisoformat(argv[argv.index("--since") + 1])
    return today - timedelta(days=int(os.getenv("LAKE_SINCE_DAYS", "2")) - 1)


def merge_new(spark, df, path: str, keys: list[str], partition: str) -> int:
    """Insert rows whose key is not in the table yet: a rerun adds nothing twice. Returns the rows inserted."""
    from delta.tables import DeltaTable

    if not DeltaTable.isDeltaTable(spark, path):
        df.write.format("delta").partitionBy(partition).save(path)
        return df.count()
    cond = " AND ".join(f"t.`{k}` = s.`{k}`" for k in keys)
    table = DeltaTable.forPath(spark, path)
    table.alias("t").merge(df.alias("s"), cond).whenNotMatchedInsertAll().execute()
    metrics = table.history(1).collect()[0]["operationMetrics"] or {}
    return int(metrics.get("numTargetRowsInserted", 0))


def replace_days(df, path: str, partition: str, days: list) -> None:
    """Rewrite only the processed days of a staging table (a snapshot replaces the one of the same day)."""
    if not days:
        return
    where = f"{partition} IN ({sql_list([str(d) for d in days])})"
    (
        df.write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", where)
        .option("mergeSchema", "true")
        .partitionBy(partition)
        .save(path)
    )


def main() -> None:
    from delta.tables import DeltaTable
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F

    spark = SparkSession.builder.appName("raw_to_staging").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    since = since_date(sys.argv, date.today())
    run_id = str(uuid.uuid4())
    run_at = datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: UP017 (Python 3.10 in the Spark image)
    runs = []

    events_path = f"{RAW}/events"
    if DeltaTable.isDeltaTable(spark, events_path):
        events = spark.read.format("delta").load(events_path).where(F.col("ingest_date") >= F.lit(since))
        for topic, contract_name in TOPIC_CONTRACTS.items():
            start = time.monotonic()
            raw_df = events.where(F.col("topic") == topic).cache()
            read = raw_df.count()
            staged, quarantined = stage_events(raw_df, load_contract(contract_name), topic)
            staged, quarantined = staged.cache(), quarantined.cache()
            valid, bad = staged.count(), quarantined.count()
            written = merge_new(spark, staged, f"{STAGING}/events/{topic}", ["event_id"], "event_date") if valid else 0
            if bad:
                merge_new(
                    spark,
                    quarantined.withColumn("ingest_date", F.to_date("ingested_at")),
                    f"{QUARANTINE}/events/{topic}",
                    ["topic", "kafka_partition", "kafka_offset"],
                    "ingest_date",
                )
            seconds = time.monotonic() - start
            dupes = read - valid - bad
            runs.append((run_id, run_at, f"events/{topic}", read, valid, bad, dupes, written, round(seconds, 2)))
            line = f"staged events/{topic}: " + counts(read, valid, bad, dupes, written)
            print(line + timing(seconds, read), flush=True)
            raw_df.unpersist()

    salt = os.getenv("LAKE_HASH_SALT")
    for schema, table in TABLE_RULES:
        path = f"{RAW}/postgres/{schema}/{table}"
        if not DeltaTable.isDeltaTable(spark, path):
            print(f"skipped postgres/{schema}/{table}: not extracted yet (make lake-extract)", flush=True)
            continue
        start = time.monotonic()
        raw_df = spark.read.format("delta").load(path).where(F.col("ingest_date") >= F.lit(since))
        staged, quarantined = stage_table(raw_df, schema, table, salt)
        staged, quarantined = staged.cache(), quarantined.cache()
        dates = staged.select("snapshot_date").union(quarantined.select("snapshot_date")).distinct()
        days = [r[0] for r in dates.collect()]
        read = latest_snapshot_per_day(raw_df).count()
        valid, bad = staged.count(), quarantined.count()
        replace_days(staged, f"{STAGING}/postgres/{schema}/{table}", "snapshot_date", days)
        replace_days(quarantined, f"{QUARANTINE}/postgres/{schema}/{table}", "snapshot_date", days)
        seconds = time.monotonic() - start
        runs.append((run_id, run_at, f"postgres/{schema}/{table}", read, valid, bad, 0, valid, round(seconds, 2)))
        line = f"staged postgres/{schema}/{table}: " + counts(read, valid, bad, 0, valid)
        print(line + timing(seconds, read), flush=True)

    catalog_path = f"{RAW}/mongo/catalog"
    if DeltaTable.isDeltaTable(spark, catalog_path):
        start = time.monotonic()
        raw_df = spark.read.format("delta").load(catalog_path).where(F.col("ingest_date") >= F.lit(since))
        staged, quarantined = stage_catalog(raw_df)
        staged, quarantined = staged.cache(), quarantined.cache()
        dates = staged.select("snapshot_date").union(quarantined.select("snapshot_date")).distinct()
        days = [r[0] for r in dates.collect()]
        read = latest_snapshot_per_day(raw_df).count()
        valid, bad = staged.count(), quarantined.count()
        replace_days(staged, f"{STAGING}/mongo/catalog", "snapshot_date", days)
        replace_days(quarantined, f"{QUARANTINE}/mongo/catalog", "snapshot_date", days)
        seconds = time.monotonic() - start
        runs.append((run_id, run_at, "mongo/catalog", read, valid, bad, 0, valid, round(seconds, 2)))
        print("staged mongo/catalog: " + counts(read, valid, bad, 0, valid) + timing(seconds, read), flush=True)
    else:
        print("skipped mongo/catalog: not extracted yet (make lake-extract-catalog)", flush=True)

    spark.createDataFrame(
        runs,
        "run_id string, run_at timestamp, dataset string, rows_read long, rows_valid long, "
        "rows_quarantined long, duplicates_dropped long, rows_written long, seconds double",
    ).write.format("delta").mode("append").option("mergeSchema", "true").save(
        RUNS_PATH
    )  # 2026-12-05: +seconds, rows_written
    print(f"run {run_id}: {len(runs)} datasets staged since {since}", flush=True)
    spark.stop()


if __name__ == "__main__":
    main()
