"""Batch Spark : catalogue produits MongoDB -> table Delta dans la zone raw du lake (volet 2).

Le catalogue est la source semi-structurée de la plateforme : chaque produit a ses propres `attributes`
(une souris sans fil n'a pas de câble, certaines n'ont pas de poids, les poids sont entiers ou décimaux).
- lit market.catalog avec l'utilisateur MongoDB en lecture seule analytics_reader (rôle "read" sur market seulement),
  via le connecteur MongoDB Spark ; le mot de passe vient seulement de l'environnement (.env)
- garde chaque document entier, tel que reçu : `document` est son texte JSON (tous les champs, attributs imbriqués
  compris), à côté de `product_id` et du `_id` MongoDB. Le schéma de la table raw ne change jamais quand un
  produit reçoit un nouvel attribut : la structure n'est lue qu'en staging (règle de la zone raw : rien de modifié)
- ajout seulement : chaque lancement ajoute un snapshot complet marqué `_batch_id`, `_extracted_at`, `_source`,
  partitionné par ingest_date (mêmes règles que batch_postgres_to_raw)
- écrit une ligne dans raw/mongo/_runs (documents lus, durée)

Lancement : make lake-extract-catalog   (docker compose run du service spark-batch)
"""

import os
import sys
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import quote_plus

DATABASE = "market"
COLLECTIONS = ["catalog"]  # laissé de côté exprès : counters (séquence technique de product_id)
RAW_ROOT = "s3a://raw/mongo"
RUNS_PATH = f"{RAW_ROOT}/_runs"


def raw_path(collection: str) -> str:
    return f"{RAW_ROOT}/{collection}"


def mongo_uri(env: dict | None = None) -> str:
    """Connexion de l'utilisateur en lecture seule. Le mot de passe vient seulement de l'environnement (.env)."""
    env = os.environ if env is None else env
    password = env.get("ANALYTICS_DB_PASSWORD")
    if not password:
        raise SystemExit("ANALYTICS_DB_PASSWORD is not set (see .env)")
    host = env.get("MONGO_HOST", "mongo")
    port = env.get("MONGO_PORT", "27017")
    return f"mongodb://analytics_reader:{quote_plus(password)}@{host}:{port}/{DATABASE}?authSource={DATABASE}"


def summary_line(collection: str, rows: int, seconds: float) -> str:
    return f"extracted mongo {DATABASE}.{collection}: {rows} documents in {seconds:.1f}s"


# ---------------------------------------------------------------- transformation (DataFrame en entrée, DataFrame en
# sortie)


def to_raw(docs, collection: str, batch_id: str, extracted_at: datetime):
    """Documents lus par le connecteur -> lignes raw : le document entier en texte JSON, plus la traçabilité."""
    from pyspark.sql import functions as F
    from pyspark.sql import types as T

    fields = [c for c in docs.columns if c != "_id"]
    product_id = F.col("product_id").cast("long") if "product_id" in docs.columns else F.lit(None).cast("long")
    if "_id" not in docs.columns:
        mongo_id = F.lit(None).cast("string")
    elif isinstance(docs.schema["_id"].dataType, T.StringType):  # un ObjectId est lu comme son texte hexadécimal
        mongo_id = F.col("_id")
    else:  # tout autre type de _id : son texte JSON
        mongo_id = F.to_json(F.struct("_id"))
    return docs.select(
        mongo_id.alias("mongo_id"),
        product_id.alias("product_id"),
        F.to_json(F.struct(*[F.col(f"`{c}`") for c in fields])).alias("document"),
        F.lit(batch_id).alias("_batch_id"),
        F.lit(extracted_at).cast("timestamp").alias("_extracted_at"),
        F.lit(f"mongo:{DATABASE}.{collection}").alias("_source"),
        F.to_date(F.lit(extracted_at).cast("timestamp")).alias("ingest_date"),
    )


# ---------------------------------------------------------------- IO


def main() -> None:
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F

    spark = SparkSession.builder.appName("batch_mongo_to_raw").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    uri = mongo_uri()
    batch_id = str(uuid.uuid4())
    extracted_at = datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: UP017 (Python 3.10 in the Spark image)
    runs, failed = [], []

    for collection in COLLECTIONS:
        start = time.monotonic()
        try:
            docs = (
                spark.read.format("mongodb")
                .option("connection.uri", uri)
                .option("database", DATABASE)
                .option("collection", collection)
                .load()
            )
            to_raw(docs, collection, batch_id, extracted_at).write.format("delta").mode("append").partitionBy(
                "ingest_date"
            ).save(raw_path(collection))
            rows = spark.read.format("delta").load(raw_path(collection)).where(F.col("_batch_id") == batch_id).count()
            status = "ok"
        except Exception as exc:  # le signaler et sortir en 1 à la fin, comme l'extraction PostgreSQL
            rows, status = 0, f"failed: {type(exc).__name__}: {str(exc)[:300]}"
            failed.append(collection)
        seconds = time.monotonic() - start
        print(summary_line(collection, rows, seconds) if status == "ok" else f"{collection} {status}", flush=True)
        runs.append((batch_id, extracted_at, DATABASE, collection, rows, round(seconds, 2), status))

    spark.createDataFrame(
        runs,
        "batch_id string, extracted_at timestamp, database string, collection string, "
        "rows long, seconds double, status string",
    ).write.format("delta").mode("append").save(RUNS_PATH)

    print(f"batch {batch_id}: {len(COLLECTIONS) - len(failed)}/{len(COLLECTIONS)} collections extracted", flush=True)
    spark.stop()
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
