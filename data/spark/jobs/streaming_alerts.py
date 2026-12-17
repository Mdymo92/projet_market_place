"""Spark Structured Streaming : KPI par minute et alertes, directement depuis Kafka (volet 4).

Lit les topics clicks, orders, payments, inventory (à partir de maintenant : startingOffsets=latest), parsés avec les
schémas de leurs contrats, et lance trois requêtes de streaming (déclenchement toutes les 10 s, checkpoints sur MinIO) :

1. KPI par minute    fenêtres fixes d'1 minute sur l'heure d'événement, watermark 2 min, mode update : chaque
   déclenchement
                     fait un MERGE des fenêtres ouvertes dans consumption/realtime_kpis (vues, paniers, passages en
                     caisse, commandes,
                     chiffre d'affaires, paiements, paiements échoués, latence d'ingestion). À partir de ces fenêtres :
                       order_spike       passages en caisse + commandes en une minute au-dessus de ORDER_SPIKE_PER_MIN
                       payment_failure   plus de 20 % de paiements échoués en une minute (au moins 5 paiements)
2. Sessions          fenêtres de session (écart 2 min) sur les clics, mode append :
                       abandoned_cart    un client identifié a ajouté au panier et est parti sans passer en caisse
3. Stock             sans état sur les événements stock_changed, plus une somme courante par entrepôt :
                       low_stock         une ligne produit à LOW_STOCK_THRESHOLD unités ou moins
                       warehouse_saturation  stock / capacité au-dessus de 90 % (au démarrage : snapshot PostgreSQL lu
                                         avec analytics_reader, puis + chaque delta de stock)

Chaque alerte a un alert_id déterministe : seules les alertes jamais vues sont publiées sur le topic Kafka `alerts`
(contrat contracts/events/alert.json), puis ajoutées à consumption/alerts. Les ids déjà stockés sont lus
une fois au démarrage et gardés dans le driver (KnownAlerts) : les relire dans la table à chaque sauvegarde faisait
durer chaque
micro-batch 40 à 85 s sur un portable. Un micro-batch rejoué peut publier une alerte deux fois au pire (at least
once) ; les consommateurs écartent le même alert_id. La table est compactée (OPTIMIZE) au démarrage et tous les 100
ajouts.
Les trois requêtes lancent leurs micro-batchs dans des threads parallèles du même driver et écrivent toutes dans
consumption/alerts :
save_alerts prend un verrou, pour qu'elles partagent KNOWN sans risque (il a été ajouté quand elles faisaient des
MERGE : deux MERGE sur la même
partition échouaient avec ConcurrentAppendException et les alertes arrivaient avec des minutes de retard).

Lancement : toujours actif dans le conteneur spark-alerts (profil data).
"""

import functools
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # les autres jobs de data/spark/jobs
import stream_metrics  # noqa: E402  offsets read, for the Kafka lag in Prometheus
from raw_to_staging import envelope_schema, load_contract  # noqa: E402  same contracts and parsing as the batch

CONSUMPTION = "s3a://consumption"
KPIS_PATH = f"{CONSUMPTION}/realtime_kpis"
ALERTS_PATH = f"{CONSUMPTION}/alerts"
CHECKPOINTS = "s3a://checkpoints/streaming_alerts"
TOPICS = {"clicks": "click", "orders": "order", "payments": "payment", "inventory": "stock_changed"}

# le générateur fait environ 70 passages en caisse par minute en mode normal, 750 en mode black_friday
ORDER_SPIKE_PER_MIN = int(os.getenv("ORDER_SPIKE_PER_MIN", "200"))
PAYMENT_FAILURE_RATE = 0.2
PAYMENT_FAILURE_MIN_PAYMENTS = 5
LOW_STOCK_THRESHOLD = int(os.getenv("LOW_STOCK_THRESHOLD", "5"))
SATURATION = 0.9
SESSION_GAP = "2 minutes"
WATERMARK = "2 minutes"

# une ligne à plat par événement, quel que soit son topic (les champs absents sont NULL)
COLUMNS = {
    "session_id": "string",
    "customer_id": "long",
    "product_id": "long",
    "warehouse_id": "long",
    "delta": "long",
    "quantity_after": "long",
    "order_id": "long",
    "total_cents": "long",
    "amount_cents": "long",
}


# ---------------------------------------------------------------- parsing


def flatten(kafka_df, topic: str, contract):
    """Lignes Kafka d'un topic -> topic, event_type, occurred_at, kafka_ts et les COLUMNS."""
    from pyspark.sql import functions as F

    parsed = kafka_df.where(F.col("topic") == topic).withColumn(
        "e", F.from_json(F.col("value").cast("string"), envelope_schema(contract))
    )
    fields = {f.name for f in contract.fields}
    return (
        parsed.where(F.col("e.event_id").isNotNull())
        .select(
            F.lit(topic).alias("topic"),
            F.col("e.event_type").alias("event_type"),
            F.to_timestamp("e.occurred_at").alias("occurred_at"),
            F.col("timestamp").alias("kafka_ts"),
            *[(F.col(f"e.payload.{c}") if c in fields else F.lit(None)).cast(t).alias(c) for c, t in COLUMNS.items()],
        )
        .where(F.col("occurred_at").isNotNull())
    )


def ms_between(later, earlier):
    from pyspark.sql import functions as F

    return (F.unix_micros(later) - F.unix_micros(earlier)) / 1000.0


# ---------------------------------------------------------------- 1. KPI par minute


def kpis_per_minute(events):
    from pyspark.sql import functions as F

    def n(cond):
        return F.sum(F.when(cond, 1).otherwise(0)).cast("long")

    et = F.col("event_type")
    return (
        events.withWatermark("occurred_at", WATERMARK)
        .groupBy(F.window("occurred_at", "1 minute"))
        .agg(
            n(et == "product_view").alias("product_views"),
            n(et == "add_to_cart").alias("add_to_cart"),
            n(et == "checkout_started").alias("checkouts"),
            n(et == "order_created").alias("orders"),
            F.sum(F.when(et == "order_paid", F.col("total_cents")).otherwise(0)).cast("long").alias("revenue_cents"),
            n(F.col("topic") == "payments").alias("payments"),
            n(et == "payment_failed").alias("payments_failed"),
            F.count(F.lit(1)).cast("long").alias("events"),
            F.avg(ms_between(F.col("kafka_ts"), F.col("occurred_at"))).alias("avg_ingest_latency_ms"),
            F.max(ms_between(F.col("kafka_ts"), F.col("occurred_at"))).alias("max_ingest_latency_ms"),
        )
        .select(
            F.col("window.start").alias("window_start"),
            F.col("window.end").alias("window_end"),
            "*",
        )
        .drop("window")
        .withColumn("day", F.to_date("window_start"))
    )


def alert_columns(df, alert_type, alert_id, severity, message, at, window_start=None, window_end=None, context=None):
    """La ligne d'alerte commune : alert_id, type, severity, message, at, window, context (texte JSON)."""
    from pyspark.sql import functions as F

    null_ts = F.lit(None).cast("timestamp")
    return df.select(
        alert_id.alias("alert_id"),
        F.lit(alert_type).alias("type"),
        severity.alias("severity"),
        message.alias("message"),
        at.alias("at"),
        (window_start if window_start is not None else null_ts).alias("window_start"),
        (window_end if window_end is not None else null_ts).alias("window_end"),
        (F.to_json(context) if context is not None else F.lit(None).cast("string")).alias("context"),
    )


def window_alerts(kpis, spike_per_min: int = ORDER_SPIKE_PER_MIN):
    """order_spike et payment_failure à partir des KPI par minute (fenêtres ouvertes comprises : alerte dès que ça
    arrive)."""
    from pyspark.sql import functions as F

    ws = F.date_format("window_start", "yyyy-MM-dd'T'HH:mm")
    buying = F.col("checkouts") + F.col("orders")
    spikes = alert_columns(
        kpis.where(buying > spike_per_min),
        "order_spike",
        F.concat(F.lit("order_spike:"), ws),
        F.when(buying > 2 * spike_per_min, F.lit("critical")).otherwise(F.lit("warning")),
        F.format_string("%d passages en caisse et commandes en une minute (seuil %d)", buying, F.lit(spike_per_min)),
        F.col("window_start"),  # la latence d'une alerte de fenêtre compte à partir du début de sa minute
        F.col("window_start"),
        F.col("window_end"),
        F.struct(buying.alias("count"), F.lit(spike_per_min).alias("threshold")),
    )
    rate = F.col("payments_failed") / F.col("payments")
    failures = alert_columns(
        kpis.where((F.col("payments") >= PAYMENT_FAILURE_MIN_PAYMENTS) & (rate > PAYMENT_FAILURE_RATE)),
        "payment_failure",
        F.concat(F.lit("payment_failure:"), ws),
        F.when(rate > 0.5, F.lit("critical")).otherwise(F.lit("warning")),
        F.format_string(
            "%.0f %% des paiements ont échoué en une minute (%d sur %d)", rate * 100, "payments_failed", "payments"
        ),
        F.col("window_start"),
        F.col("window_start"),
        F.col("window_end"),
        F.struct("payments", "payments_failed"),
    )
    return spikes.unionByName(failures)


# ---------------------------------------------------------------- 2. paniers abandonnés


def sessions(clicks):
    from pyspark.sql import functions as F

    def n(event_type):
        return F.sum(F.when(F.col("event_type") == event_type, 1).otherwise(0)).cast("long")

    return (
        clicks.withWatermark("occurred_at", WATERMARK)
        .groupBy(F.session_window("occurred_at", SESSION_GAP), "session_id")
        .agg(
            F.max("customer_id").alias("customer_id"),
            n("add_to_cart").alias("add_to_cart"),
            n("checkout_started").alias("checkouts"),
            F.max("occurred_at").alias("last_event_at"),
        )
    )


def abandoned_cart_alerts(session_rows):
    """Seulement les clients identifiés : ce sont eux que la boutique peut relancer sur leur panier."""
    from pyspark.sql import functions as F

    left = session_rows.where((F.col("add_to_cart") > 0) & (F.col("checkouts") == 0) & F.col("customer_id").isNotNull())
    return alert_columns(
        left,
        "abandoned_cart",
        F.concat(F.lit("abandoned_cart:"), F.col("session_id")),
        F.lit("info"),
        F.format_string("Le client %d a laissé %d produit(s) dans son panier", "customer_id", "add_to_cart"),
        F.col("last_event_at"),
        F.col("session_window.start"),
        F.col("session_window.end"),
        F.struct("customer_id", "session_id", F.col("add_to_cart").alias("items")),
    )


# ---------------------------------------------------------------- 3. stock


def low_stock_alerts(stock_events, threshold: int = LOW_STOCK_THRESHOLD):
    """Une alerte par ligne produit et par heure au plus (l'id contient l'heure)."""
    from pyspark.sql import functions as F

    low = stock_events.where(F.col("quantity_after") <= threshold)
    hour = F.date_format("occurred_at", "yyyy-MM-dd'T'HH")
    return alert_columns(
        low,
        "low_stock",
        F.concat_ws(":", F.lit("low_stock"), "product_id", "warehouse_id", hour),
        F.when(F.col("quantity_after") <= 0, F.lit("critical")).otherwise(F.lit("warning")),
        F.when(
            F.col("quantity_after") <= 0,
            F.format_string("Produit %d : rupture de stock dans l'entrepôt %d", "product_id", "warehouse_id"),
        ).otherwise(
            F.format_string(
                "Produit %d : plus que %d en stock dans l'entrepôt %d", "product_id", "quantity_after", "warehouse_id"
            )
        ),
        F.col("occurred_at"),
        context=F.struct("product_id", "warehouse_id", "quantity_after"),
    )


def warehouse_alerts(levels, at):
    """levels : warehouse_id, name, capacity_units, stored_units. Une alerte par entrepôt et par jour au plus."""
    from pyspark.sql import functions as F

    fill = F.col("stored_units") / F.col("capacity_units")
    full = levels.withColumn("fill_rate", fill).where(F.col("fill_rate") > SATURATION)
    return alert_columns(
        full,
        "warehouse_saturation",
        F.concat_ws(":", F.lit("warehouse_saturation"), "warehouse_id", F.date_format(at, "yyyy-MM-dd")),
        F.when(F.col("fill_rate") > 0.98, F.lit("critical")).otherwise(F.lit("warning")),
        F.format_string("%s est plein à %.0f %%", "name", F.col("fill_rate") * 100),
        at,
        context=F.struct("warehouse_id", "stored_units", "capacity_units", F.round("fill_rate", 4).alias("fill_rate")),
    )


def apply_deltas(levels, stock_events):
    """Stock courant par entrepôt : niveau précédent + les deltas des nouveaux événements de stock."""
    from pyspark.sql import functions as F

    moved = stock_events.groupBy("warehouse_id").agg(F.sum("delta").alias("moved"))
    return (
        levels.join(moved, "warehouse_id", "left")
        .withColumn("stored_units", (F.col("stored_units") + F.coalesce(F.col("moved"), F.lit(0))).cast("long"))
        .drop("moved")
    )


# ---------------------------------------------------------------- sink des alertes


def to_alert_event(alerts):
    """Lignes d'alerte -> enregistrements Kafka (clé alert_id, valeur = contracts/events/alert.json)."""
    from pyspark.sql import functions as F

    iso = "yyyy-MM-dd'T'HH:mm:ss.SSSXXX"
    payload = F.struct(
        "alert_id",
        "severity",
        "message",
        F.date_format("window_start", iso).alias("window_start"),
        F.date_format("window_end", iso).alias("window_end"),
        F.from_json(F.coalesce("context", F.lit("{}")), "map<string,string>").alias("context"),
    )
    value = F.to_json(
        F.struct(
            F.expr("uuid()").alias("event_id"),
            F.col("type").alias("event_type"),
            F.date_format("at", iso).alias("occurred_at"),
            F.lit("spark-alerts").alias("producer"),
            payload.alias("payload"),
        )
    )
    return alerts.select(F.col("alert_id").alias("key"), value.alias("value"))


def one_at_a_time(fn):
    """Sérialise les appels de fn entre threads (les micro-batchs des trois requêtes)."""
    lock = threading.Lock()

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with lock:
            return fn(*args, **kwargs)

    return wrapper


class KnownAlerts:
    """alert_id de chaque alerte stockée, gardé dans le driver : lu une fois depuis la table, puis complété à chaque
    sauvegarde.

    Avant, chaque sauvegarde relisait alert_id dans toute la table pour trouver les nouvelles alertes : avec ~1 500
    petits fichiers sur
    MinIO, 4 sauvegardes par tour des trois requêtes, l'une après l'autre, un micro-batch prenait 40 à 85 s au lieu de
    10 s et le lag Kafka atteignait 200 s sur un portable. Quelques milliers d'ids par jour tiennent en mémoire.
    """

    def __init__(self) -> None:
        self.ids: set[str] | None = None
        self.appends_since_compaction = 0
        self.days_to_compact: set[str] = set()

    def load(self, spark) -> set[str]:
        if self.ids is None:
            from delta.tables import DeltaTable

            self.ids = set()
            if DeltaTable.isDeltaTable(spark, ALERTS_PATH):
                rows = spark.read.format("delta").load(ALERTS_PATH).select("alert_id").distinct().collect()
                self.ids = {r.alert_id for r in rows}
            print(f"alerts: {len(self.ids)} known alert ids loaded", flush=True)
        return self.ids


KNOWN = KnownAlerts()
# chaque nouveau lot d'alertes ajoute un petit fichier par jour : compacter les jours écrits tous les COMPACT_EVERY
# ajouts
COMPACT_EVERY = int(os.getenv("ALERTS_COMPACT_EVERY", "100"))


def compact_alerts(spark, days=None) -> None:
    """OPTIMIZE Delta (bin-packing) de la table des alertes, en entier ou seulement certaines partitions `day`.

    Les lecteurs gardent leur snapshot et les ajouts n'entrent pas en conflit avec lui ; les anciens fichiers
    restent jusqu'à un VACUUM.
    """
    from delta.tables import DeltaTable

    if not DeltaTable.isDeltaTable(spark, ALERTS_PATH):
        return
    started = time.monotonic()
    optimize = DeltaTable.forPath(spark, ALERTS_PATH).optimize()
    if days:
        optimize = optimize.where(" OR ".join(f"day = '{d}'" for d in sorted(days)))
    metrics = optimize.executeCompaction().select("metrics.numFilesRemoved", "metrics.numFilesAdded").first()
    removed, added = (metrics[0], metrics[1]) if metrics else (0, 0)
    took = time.monotonic() - started
    which = ", ".join(sorted(days)) if days else "all days"
    print(f"alerts compaction ({which}): {removed} files -> {added} in {took:.1f} s", flush=True)


def new_alert_rows(rows, known: set[str]) -> list:
    """Lignes dont l'alert_id n'a jamais été stocké, chaque id une fois (la première ligne gagne)."""
    fresh, seen = [], set()
    for row in rows:
        if row.alert_id not in known and row.alert_id not in seen:
            seen.add(row.alert_id)
            fresh.append(row)
    return fresh


def publish_alerts(alerts, bootstrap: str) -> None:
    to_alert_event(alerts).write.format("kafka").option("kafka.bootstrap.servers", bootstrap).option(
        "topic", "alerts"
    ).save()


@one_at_a_time
def save_alerts(spark, alerts, bootstrap: str) -> int:
    """Garde seulement les alertes jamais vues, les publie sur Kafka, puis les ajoute à la table. Renvoie leur nombre.

    Un micro-batch lève une poignée d'alertes au plus : elles sont ramenées au driver et comparées aux
    alert_id déjà stockés (KNOWN), donc la table n'est jamais lue ici. De simples ajouts, pas de MERGE : Delta ne
    fait jamais entrer deux ajouts en conflit, et le verrou garde KNOWN cohérent entre les trois requêtes.
    """
    from datetime import datetime, timezone

    from pyspark.sql import functions as F

    fresh = new_alert_rows(alerts.collect(), KNOWN.load(spark))
    if not fresh:
        return 0
    detected_at = F.lit(datetime.now(timezone.utc)).cast("timestamp")  # noqa: UP017  Python 3.10 in the image
    new = (
        spark.createDataFrame(fresh, alerts.schema)
        .withColumn("detected_at", detected_at)
        .withColumn("latency_ms", ms_between(detected_at, F.col("at")))
        .withColumn("day", F.to_date("at"))
    )
    # Kafka d'abord : si l'ajout échoue ensuite, le rejeu publie à nouveau et les consommateurs écartent le même
    # alert_id ;
    # dans l'autre sens, une alerte pourrait être stockée et jamais publiée
    publish_alerts(new, bootstrap)
    new.write.format("delta").mode("append").partitionBy("day").save(ALERTS_PATH)
    KNOWN.ids.update(row.alert_id for row in fresh)
    KNOWN.days_to_compact.update(row.at.date().isoformat() for row in fresh if row.at is not None)
    KNOWN.appends_since_compaction += 1
    if KNOWN.appends_since_compaction >= COMPACT_EVERY:
        KNOWN.appends_since_compaction = 0
        try:
            compact_alerts(spark, KNOWN.days_to_compact)
            KNOWN.days_to_compact = set()
        except Exception as error:  # noqa: BLE001  the alerts are saved; the files wait for the next try
            print(f"alerts compaction failed: {error}", flush=True)
    return len(fresh)


# ---------------------------------------------------------------- IO


def warehouse_snapshot(spark):
    """Stock par entrepôt au démarrage, lu avec le rôle en lecture seule (mêmes options que l'extraction batch)."""
    from batch_postgres_to_raw import jdbc_options

    opts = jdbc_options()
    query = (
        "(SELECT w.id AS warehouse_id, w.name, w.capacity_units, COALESCE(SUM(s.quantity), 0) AS stored_units "
        "FROM inventory.warehouses w LEFT JOIN inventory.stock s ON s.warehouse_id = w.id "
        "GROUP BY w.id, w.name, w.capacity_units) AS levels"
    )
    return spark.read.format("jdbc").options(**opts, dbtable=query).load()


def main() -> None:
    from delta.tables import DeltaTable
    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F

    spark = SparkSession.builder.appName("streaming_alerts").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    bootstrap = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
    stream_metrics.install(spark)
    try:
        # les petits fichiers des lancements précédents, une fois, avant que les requêtes démarrent
        compact_alerts(spark)
    except Exception as error:  # noqa: BLE001  a failed compaction only leaves the files as they were
        print(f"alerts compaction skipped: {error}", flush=True)
    KNOWN.load(spark)

    kafka = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", bootstrap)
        .option("subscribe", ",".join(TOPICS))
        .option("startingOffsets", "latest")
        .option("failOnDataLoss", "false")
        .load()
    )
    contracts = {topic: load_contract(name) for topic, name in TOPICS.items()}
    events = None
    for topic, contract in contracts.items():
        flat = flatten(kafka, topic, contract)
        events = flat if events is None else events.unionByName(flat)

    # 1. KPI par minute (+ order_spike, payment_failure)
    def kpis_batch(batch, batch_id):
        started = time.monotonic()
        batch = batch.cache()
        if DeltaTable.isDeltaTable(spark, KPIS_PATH):
            # le jour d'abord : Delta ne lit que les partitions des fenêtres ouvertes, pas toute la table
            DeltaTable.forPath(spark, KPIS_PATH).alias("t").merge(
                batch.alias("s"), "t.day = s.day AND t.window_start = s.window_start"
            ).whenMatchedUpdateAll().whenNotMatchedInsertAll().execute()
        else:
            batch.write.format("delta").partitionBy("day").save(KPIS_PATH)
        new = save_alerts(spark, window_alerts(batch), bootstrap)
        took = time.monotonic() - started
        print(f"kpis batch {batch_id}: {batch.count()} windows, {new} new alerts in {took:.1f} s", flush=True)
        batch.unpersist()

    # 2. sessions (+ abandoned_cart)
    def sessions_batch(batch, batch_id):
        started = time.monotonic()
        new = save_alerts(spark, abandoned_cart_alerts(batch), bootstrap)
        took = time.monotonic() - started
        print(f"sessions batch {batch_id}: {new} new abandoned cart alerts in {took:.1f} s", flush=True)

    # 3. stock (+ low_stock, warehouse_saturation)
    base = warehouse_snapshot(spark).cache()
    print(f"warehouse snapshot: {base.count()} warehouses", flush=True)
    print(
        f"startup: {save_alerts(spark, warehouse_alerts(base, F.current_timestamp()), bootstrap)} new alerts",
        flush=True,
    )

    def stock_batch(batch, batch_id):
        # `base` contient le stock courant par entrepôt : snapshot au démarrage + chaque delta vu depuis
        nonlocal base
        # aucun événement de stock en 10 s (la plupart du temps) : rien n'a bougé, laisser les cœurs aux KPI
        if batch.isEmpty():
            return
        started = time.monotonic()
        low = save_alerts(spark, low_stock_alerts(batch), bootstrap)
        base = apply_deltas(base, batch).localCheckpoint()
        full = save_alerts(spark, warehouse_alerts(base, F.current_timestamp()), bootstrap)
        took = time.monotonic() - started
        print(f"stock batch {batch_id}: {low} low stock, {full} saturation alerts in {took:.1f} s", flush=True)

    queries = [
        kpis_per_minute(events)
        .writeStream.outputMode("update")
        .foreachBatch(kpis_batch)
        .option("checkpointLocation", f"{CHECKPOINTS}/kpis")
        .queryName("alerts_kpis")
        .trigger(processingTime="10 seconds")
        .start(),
        sessions(events.where(F.col("topic") == "clicks"))
        .writeStream.outputMode("append")
        .foreachBatch(sessions_batch)
        .option("checkpointLocation", f"{CHECKPOINTS}/sessions")
        .queryName("alerts_sessions")
        .trigger(processingTime="10 seconds")
        .start(),
        events.where((F.col("topic") == "inventory") & F.col("warehouse_id").isNotNull())
        .writeStream.foreachBatch(stock_batch)
        .option("checkpointLocation", f"{CHECKPOINTS}/stock")
        .queryName("alerts_stock")
        .trigger(processingTime="10 seconds")
        .start(),
    ]
    print(f"streaming_alerts started: {len(queries)} queries", flush=True)
    spark.streams.awaitAnyTermination()


if __name__ == "__main__":
    print(json.dumps({"order_spike_per_min": ORDER_SPIKE_PER_MIN, "low_stock_threshold": LOW_STOCK_THRESHOLD}))
    main()
