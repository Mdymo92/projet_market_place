"""Batch Spark : zone raw du lake -> zone staging, lignes invalides -> quarantine (volet 2).

Événements (raw/events, écrits par kafka_to_raw) :
  - JSON parsé avec le schéma de son contrat (contracts/events/*.json) : contrat d'abord, aucun schéma écrit ici
  - contrôles issus du contrat : event_id, event_type dans l'enum, occurred_at une date-heure, champs obligatoires,
    enums et minimums du payload ; plus quelques règles métier (montants >= 0)
  - dédoublonnés sur event_id (Kafka livre at least once), aussi d'un lancement à l'autre (MERGE Delta)
  - staging/events/<topic>, partitionné par event_date
Extractions PostgreSQL (raw/postgres, écrites par batch_postgres_to_raw) :
  - seulement le dernier snapshot de chaque jour, contrôles sur les clés, montants et quantités
  - email client remplacé par email_hash = SHA-256(sel + email normalisé), nom retiré (RGPD)
  - staging/postgres/<schéma>/<table>, partitionné par snapshot_date
Catalogue MongoDB (raw/mongo/catalog, écrit par batch_mongo_to_raw) :
  - dernier snapshot de chaque jour ; chaque document parsé avec les champs du validateur de la collection
    (services/catalog-service/mongo/01_catalog.js) ; les `attributes` libres restent en texte JSON et
    ceux dont les analyses ont besoin deviennent des colonnes typées (marque, connexion, poids, DPI, ...)
  - contrôles issus du validateur (product_id, name, category, price, status, product_id unique)
    plus les attributs typés (un poids ou un DPI, quand il est présent, est un nombre positif)
  - staging/mongo/catalog, partitionné par snapshot_date
Les lignes qui échouent à un contrôle vont dans quarantine/... avec la liste des contrôles échoués, rien n'est
écarté en silence.
Chaque lancement écrit ses comptes (lues, valides, en quarantaine, doublons, écrites) et le temps pris par chaque
jeu de données
dans staging/_runs : la base du rapport qualité (data/lake/tools/lake_quality.py, docs/qualite-donnees.md)
et de l'indicateur de débit de docs/performance.md.

Lancement : make lake-staging   (optionnel : --since AAAA-MM-JJ, par défaut : les 2 derniers jours de raw)
Les fonctions de transformation prennent et renvoient des DataFrames : data/spark/tests les lance sur un Spark local.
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

# topic Kafka -> contrat d'événement (contracts/events/<nom>.json)
TOPIC_CONTRACTS = {
    "clicks": "click",
    "orders": "order",
    "payments": "payment",
    "inventory": "stock_changed",
    "shipments": "shipment",
    "product_updated": "product_updated",
}
# règles métier que les schémas JSON n'expriment pas, en conditions Spark SQL qui doivent être vraies
EVENT_RULES = {
    "orders": {"negative_total": "total_cents >= 0"},
    "payments": {"negative_amount": "amount_cents >= 0"},
    "product_updated": {"negative_price": "price_cents IS NULL OR price_cents >= 0"},
}

# tables PostgreSQL : clé (unique dans un snapshot) et contrôles ; les clients ont en plus leurs données personnelles
# hashées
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

# catalogue MongoDB : les champs du validateur de la collection ($jsonSchema dans 01_catalog.js). `attributes` est
# lu comme son texte JSON : ses clés changent d'un produit à l'autre (semi-structuré).
CATALOG_SCHEMA = (
    "product_id long, name string, category string, price_cents long, status string, "
    "tags array<string>, description string, attributes string, indexed_at string"
)
CATALOG_STATUSES = ["active", "inactive"]
# clé d'attribut dans MongoDB (en français, comme dans la boutique) -> colonne typée de staging (nom, type Spark)
CATALOG_ATTRIBUTES = {
    "marque": ("brand", "string"),
    "connexion": ("connection", "string"),
    "poids_g": ("weight_g", "double"),  # entier ou décimal selon le produit
    "dpi_max": ("dpi_max", "long"),
    "polling_rate_hz": ("polling_rate_hz", "long"),
    "boutons": ("buttons", "long"),
    "capteur": ("sensor", "string"),
    "type_capteur": ("sensor_type", "string"),
    "prise_en_main": ("grips", "array<string>"),
}
# attributs qui doivent être un nombre positif quand le produit les a
CATALOG_POSITIVE = ["weight_g", "dpi_max", "polling_rate_hz", "buttons"]


# ---------------------------------------------------------------- contrats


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
    }.get(json_type, T.StringType())  # string, et array/object gardés comme leur texte JSON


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
    """Nom du contrôle -> condition Spark SQL que satisfait une ligne valide (sur les colonnes parsées)."""
    checks = {
        # from_json donne une struct de NULL pour un JSON cassé, donc tester le texte lui-même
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


# ---------------------------------------------------------------- transformations (DataFrame en entrée, DataFrame en
# sortie)


def with_reasons(df, checks: dict[str, str]):
    """Ajoute `_reasons` : les noms des contrôles échoués (tableau vide = valide). Une condition NULL compte comme
    échouée."""
    from pyspark.sql import functions as F

    failed = [F.when(~F.coalesce(F.expr(cond), F.lit(False)), F.lit(name)) for name, cond in checks.items()]
    return df.withColumn("_reasons", F.filter(F.array(*failed), lambda x: x.isNotNull()))


def split_valid(df):
    from pyspark.sql import functions as F

    valid = df.where(F.size("_reasons") == 0).drop("_reasons")
    rejected = df.where(F.size("_reasons") > 0)
    return valid, rejected


def parse_events(raw_df, contract: Contract):
    """Lignes raw/events d'un topic -> une colonne typée par champ du payload, traçabilité gardée."""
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
    """Kafka livre at least once : garder la première copie de chaque event_id (plus petite partition/offset)."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    first = Window.partitionBy("event_id").orderBy("ingested_at", "kafka_partition", "kafka_offset")
    return df.withColumn("_n", F.row_number().over(first)).where("_n = 1").drop("_n")


def stage_events(raw_df, contract: Contract, topic: str):
    """-> (lignes staging, lignes quarantine, doublons écartés)."""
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
    """raw/postgres garde chaque lancement ; staging garde le dernier snapshot de chaque jour."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    last = F.max("_extracted_at").over(Window.partitionBy("ingest_date"))
    return df.withColumn("_last", last).where(F.col("_extracted_at") == F.col("_last")).drop("_last")


def hash_pii(df, salt: str, column: str, drop: list[str]):
    """email_hash = SHA-256(sel + lower(trim(email))) : même client, même hash ; l'email lui-même ne quitte jamais
    raw."""
    from pyspark.sql import functions as F

    normalised = F.lower(F.trim(F.col(column)))
    hashed = F.when(F.col(column).isNull(), None).otherwise(F.sha2(F.concat(F.lit(salt), normalised), 256))
    return df.withColumn(f"{column}_hash", hashed).drop(*drop)


def stage_table(raw_df, schema: str, table: str, salt: str | None = None):
    """-> (lignes staging, lignes quarantine). Les clés en double dans un même snapshot vont toutes en quarantaine."""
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
        # la quarantaine ne contient jamais l'email non plus
        rejected = hash_pii(rejected, salt, pii["hash"], pii["drop"])
    return valid, rejected.withColumnRenamed("_reasons", "reasons").withColumnRenamed("ingest_date", "snapshot_date")


def parse_catalog(raw_df):
    """Lignes raw/mongo/catalog -> une colonne par champ du validateur, attributs typés, traçabilité gardée."""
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
            # NULL quand absent ; NULL aussi quand ce n'est pas un nombre (vérifié plus bas)
            value = raw_value.cast(spark_type)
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
    """-> (lignes staging, lignes quarantine). Mêmes règles qu'une table PostgreSQL : dernier snapshot du jour,
    un product_id trouvé deux fois dans un snapshot envoie les deux copies en quarantaine."""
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
    """Une ligne de jeu de données du log du job ; le smoke test lit 'read N, valid N, quarantined N' en début de ligne.
    lues = valides + en quarantaine + doublons ; écrites = lignes réellement ajoutées à staging (un événement relu
    par le
    lancement suivant est de nouveau valide mais pas écrit deux fois ; un snapshot remplace la copie de son jour,
    donc écrites = valides)."""
    return f"read {read}, valid {valid}, quarantined {quarantined}, duplicates {duplicates}, written {written}"


def timing(seconds: float, rows: int) -> str:
    """' in 1.2s (500 rows/s)' : ajouté à chaque ligne de jeu de données, lu par le smoke test et
    docs/performance.md."""
    rate = rows / seconds if seconds > 0 else 0.0
    return f" in {seconds:.1f}s ({rate:.0f} rows/s)"


# ---------------------------------------------------------------- E/S (Delta sur MinIO)


def since_date(argv: list[str], today: date) -> date:
    if "--since" in argv:
        return date.fromisoformat(argv[argv.index("--since") + 1])
    return today - timedelta(days=int(os.getenv("LAKE_SINCE_DAYS", "2")) - 1)


def merge_new(spark, df, path: str, keys: list[str], partition: str) -> int:
    """Insère les lignes dont la clé n'est pas encore dans la table : un nouveau lancement n'ajoute rien deux fois.
    Renvoie les lignes insérées."""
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
    """Réécrit seulement les jours traités d'une table staging (un snapshot remplace celui du même jour)."""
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
    )  # 2026-12-05 : +seconds, rows_written
    print(f"run {run_id}: {len(runs)} datasets staged since {since}", flush=True)
    spark.stop()


if __name__ == "__main__":
    main()
