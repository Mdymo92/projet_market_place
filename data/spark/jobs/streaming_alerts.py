"""Spark Structured Streaming: KPIs per minute and alerts, straight from Kafka (volet 4).

Reads the topics clicks, orders, payments, inventory (from now on: startingOffsets=latest), parsed with the
schemas of their contracts, and runs three streaming queries (trigger every 10 s, checkpoints on MinIO):

1. KPIs per minute   1-minute tumbling windows on event time, watermark 2 min, update mode: each trigger
                     MERGEs the open windows into consumption/realtime_kpis (views, carts, checkouts, orders,
                     revenue, payments, failed payments, ingest latency). From these windows:
                       order_spike       checkouts + orders in one minute above ORDER_SPIKE_PER_MIN
                       payment_failure   more than 20 % failed payments in a minute (at least 5 payments)
2. Sessions          session windows (gap 2 min) on clicks, append mode:
                       abandoned_cart    an identified customer added to cart and left without checkout
3. Stock             stateless on stock_changed events, plus a running sum per warehouse:
                       low_stock         a product line at or under LOW_STOCK_THRESHOLD units
                       warehouse_saturation  stock / capacity above 90 % (start: PostgreSQL snapshot read
                                         with analytics_reader, then + every stock delta)

Every alert has a deterministic alert_id: only alerts never seen are published on the Kafka topic `alerts`
(contract contracts/events/alert.json), then appended to consumption/alerts. The ids already stored are read
once at start and kept in the driver (KnownAlerts): reading them back from the table at every save made each
micro-batch last 40-85 s on a laptop. A replayed micro-batch can publish an alert twice at worst (at least
once); consumers drop the same alert_id. The table is compacted (OPTIMIZE) at start and every 100 appends.
The three queries run their micro-batches in parallel threads of the same driver and all write consumption/alerts:
save_alerts takes a lock, so that they share KNOWN safely (it was added when they MERGEd: two MERGEs on the same
partition failed with ConcurrentAppendException and the alerts came minutes late).

Run: always on in the spark-alerts container (profile data).
"""

import functools
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the other jobs of data/spark/jobs
import stream_metrics  # noqa: E402  offsets read, for the Kafka lag in Prometheus
from raw_to_staging import envelope_schema, load_contract  # noqa: E402  same contracts and parsing as the batch

CONSUMPTION = "s3a://consumption"
KPIS_PATH = f"{CONSUMPTION}/realtime_kpis"
ALERTS_PATH = f"{CONSUMPTION}/alerts"
CHECKPOINTS = "s3a://checkpoints/streaming_alerts"
TOPICS = {"clicks": "click", "orders": "order", "payments": "payment", "inventory": "stock_changed"}

# the generator makes about 70 checkouts a minute in normal mode, 750 in black_friday mode
ORDER_SPIKE_PER_MIN = int(os.getenv("ORDER_SPIKE_PER_MIN", "200"))
PAYMENT_FAILURE_RATE = 0.2
PAYMENT_FAILURE_MIN_PAYMENTS = 5
LOW_STOCK_THRESHOLD = int(os.getenv("LOW_STOCK_THRESHOLD", "5"))
SATURATION = 0.9
SESSION_GAP = "2 minutes"
WATERMARK = "2 minutes"

# one flat row per event, whatever its topic (missing fields are NULL)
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
    """Kafka rows of one topic -> topic, event_type, occurred_at, kafka_ts and the COLUMNS."""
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


# ---------------------------------------------------------------- 1. KPIs per minute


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
    """The common alert row: alert_id, type, severity, message, at, window, context (JSON text)."""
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
    """order_spike and payment_failure from the minute KPIs (open windows included: alert as soon as it happens)."""
    from pyspark.sql import functions as F

    ws = F.date_format("window_start", "yyyy-MM-dd'T'HH:mm")
    buying = F.col("checkouts") + F.col("orders")
    spikes = alert_columns(
        kpis.where(buying > spike_per_min),
        "order_spike",
        F.concat(F.lit("order_spike:"), ws),
        F.when(buying > 2 * spike_per_min, F.lit("critical")).otherwise(F.lit("warning")),
        F.format_string("%d passages en caisse et commandes en une minute (seuil %d)", buying, F.lit(spike_per_min)),
        F.col("window_start"),  # latency of a window alert counts from the start of its minute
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


# ---------------------------------------------------------------- 2. abandoned carts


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
    """Only identified customers: they are the ones the shop can remind of their cart."""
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
    """One alert per product line and hour at most (the id holds the hour)."""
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
    """levels: warehouse_id, name, capacity_units, stored_units. One alert per warehouse and day at most."""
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
    """Running stock per warehouse: previous level + the deltas of the new stock events."""
    from pyspark.sql import functions as F

    moved = stock_events.groupBy("warehouse_id").agg(F.sum("delta").alias("moved"))
    return (
        levels.join(moved, "warehouse_id", "left")
        .withColumn("stored_units", (F.col("stored_units") + F.coalesce(F.col("moved"), F.lit(0))).cast("long"))
        .drop("moved")
    )


# ---------------------------------------------------------------- alert sink


def to_alert_event(alerts):
    """Alert rows -> Kafka records (key alert_id, value = contracts/events/alert.json)."""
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
    """Serialize the calls of fn across threads (the micro-batches of the three queries)."""
    lock = threading.Lock()

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with lock:
            return fn(*args, **kwargs)

    return wrapper


class KnownAlerts:
    """alert_id of every stored alert, kept in the driver: read once from the table, then grown by each save.

    Before, every save read alert_id back from the whole table to find the new alerts: with ~1,500 small files on
    MinIO, 4 saves per round of the three queries, one after the other, a micro-batch took 40 to 85 s instead of
    10 s and the Kafka lag reached 200 s on a laptop. A few thousand ids a day fit in memory.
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
# each new alert batch appends one small file per day: compact the days written every COMPACT_EVERY appends
COMPACT_EVERY = int(os.getenv("ALERTS_COMPACT_EVERY", "100"))


def compact_alerts(spark, days=None) -> None:
    """Delta OPTIMIZE (bin-packing) of the alerts table, all of it or only some `day` partitions.

    Readers keep their snapshot and appends do not conflict with it; old files stay until a VACUUM.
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
    """Rows whose alert_id was never stored, each id once (first row wins)."""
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
    """Keep only alerts never seen, publish them on Kafka, then append them to the table. Returns how many.

    A micro-batch raises a handful of alerts at most: they are collected to the driver and checked against the
    alert_ids already stored (KNOWN), so the table is never read here. Plain appends, no MERGE: Delta never
    makes two appends conflict, and the lock keeps KNOWN consistent between the three queries.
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
    # Kafka first: if the append then fails, the replay publishes again and consumers drop the same alert_id;
    # the other way round, an alert could be stored and never published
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
    """Stock per warehouse at start, read with the read-only role (same options as the batch extract)."""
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
        compact_alerts(spark)  # the small files of the previous runs, once, before the queries start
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

    # 1. KPIs per minute (+ order_spike, payment_failure)
    def kpis_batch(batch, batch_id):
        started = time.monotonic()
        batch = batch.cache()
        if DeltaTable.isDeltaTable(spark, KPIS_PATH):
            # day first: Delta reads only the partitions of the open windows, not the whole table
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
        # `base` holds the running stock per warehouse: snapshot at start + every delta seen since
        nonlocal base
        if batch.isEmpty():  # no stock event in 10 s (most of the time): nothing moved, leave the cores to the KPIs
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
