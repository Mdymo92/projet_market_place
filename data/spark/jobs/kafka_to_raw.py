"""Spark Structured Streaming : chaque topic Kafka -> table Delta dans la zone raw du lake (volets 2 + 4).

- garde le JSON d'origine intact (règle de la zone raw : jamais modifié), plus les métadonnées Kafka
- partitionné par topic et date d'ingestion
- checkpoint sur MinIO : tuer le job, le relancer, il reprend aux derniers offsets committés
- sink Delta + checkpoint = exactly-once dans le lake (voir l'ADR sur les garanties de livraison)

Jobs suivants (responsable : Ilyes) : raw -> staging (typage, dédoublonnage sur event_id, hash de l'email),
fenêtres + watermark pour les KPI et les alertes -> consumption + topic alerts.
"""

import os
import sys

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # les autres modules de data/spark/jobs
import stream_metrics  # noqa: E402

TOPICS = "clicks,orders,payments,inventory,shipments,product_updated"
RAW_PATH = "s3a://raw/events"
CHECKPOINT = "s3a://checkpoints/kafka_to_raw"


def main() -> None:
    spark = SparkSession.builder.appName("kafka_to_raw").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    stream_metrics.install(spark)  # offsets lus, pour le lag Kafka dans Prometheus

    stream = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"))
        .option("subscribe", TOPICS)
        .option("startingOffsets", "earliest")
        .option("maxOffsetsPerTrigger", 50_000)  # contre-pression pendant le mode Black Friday
        # Kafka vidé (volume supprimé) alors que le checkpoint sur MinIO gardait les anciens offsets : sans ceci la
        # requête
        # s'arrête sur "offset was changed from 524 to 0" à chaque redémarrage et la zone raw n'est plus alimentée (vu
        # sur
        # le PC : 121 redémarrages). Avec, Spark logge le trou et continue depuis les nouveaux offsets ; staging
        # écarte les
        # doublons sur event_id
        .option("failOnDataLoss", "false")
        .load()
    )

    raw = stream.select(
        F.col("topic"),
        F.col("partition").alias("kafka_partition"),
        F.col("offset").alias("kafka_offset"),
        F.col("timestamp").alias("kafka_ts"),
        F.col("key").cast("string").alias("key"),
        F.col("value").cast("string").alias("value"),
        F.get_json_object(F.col("value").cast("string"), "$.event_id").alias("event_id"),
        F.current_timestamp().alias("ingested_at"),
    ).withColumn("ingest_date", F.to_date("ingested_at"))

    query = (
        raw.writeStream.format("delta")
        .outputMode("append")
        .option("checkpointLocation", CHECKPOINT)
        .partitionBy("topic", "ingest_date")
        .trigger(processingTime="10 seconds")
        .queryName("kafka_to_raw")
        .start(RAW_PATH)
    )
    query.awaitTermination()


if __name__ == "__main__":
    main()
