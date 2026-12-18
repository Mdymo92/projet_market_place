"""Batch Spark : zone staging du lake -> zone curated (volet 2).

Curated = les entités métier, propres et jointes, prêtes à être agrégées :
  orders        une ligne par commande, avec le hash de son client, les unités, et si elle compte dans le chiffre
  d'affaires
  order_lines   une ligne par ligne de commande, avec son montant
  stock_daily   stock de chaque produit dans chaque entrepôt, par jour, avec le nom et la capacité de l'entrepôt
  sessions      une ligne par session visiteur (à partir des clics) : vues, panier, passage en caisse, panier abandonné
  session_products  une ligne par session et produit regardé ou mis au panier (pour les "souris similaires")
  shipments     événements d'expédition, une ligne chacun
  products      le catalogue produits de MongoDB, une ligne par produit (son dernier snapshot en staging), avec
                les attributs typés (marque, connexion, poids, DPI, ...) et les autres en texte JSON
Les jours et heures sont comptés en Europe/Paris (LAKE_TZ) : "aujourd'hui" sur le dashboard est le jour français.
Chaque table est reconstruite depuis staging à chaque lancement (petits volumes), partitionnée par date.

Lancement : make lake-curated   (après make lake-staging)
"""

import os
import time

STAGING = "s3a://staging"
CURATED = "s3a://curated"
LAKE_TZ = os.getenv("LAKE_TZ", "Europe/Paris")

# statuts d'une commande dont l'argent est acquis (contracts/openapi/orders.yaml OrderStatus)
REVENUE_STATUSES = ["paid", "preparing", "delivered"]
NOT_REVENUE_STATUSES = ["pending", "payment_failed", "cancelled"]

TABLES = {
    "orders": "order_date",
    "order_lines": "order_date",
    "stock_daily": "snapshot_date",
    "sessions": "session_date",
    "session_products": "session_date",
    "shipments": "shipment_date",
    "products": "snapshot_date",
}


def local(column: str):
    """Timestamp UTC -> heure locale Europe/Paris (le jour et l'heure que les gens voient)."""
    from pyspark.sql import functions as F

    return F.from_utc_timestamp(F.col(column), LAKE_TZ)


def latest_snapshot(df):
    """L'état actuel d'une table PostgreSQL : son snapshot le plus récent en staging."""
    from pyspark.sql import functions as F

    last = df.agg(F.max("snapshot_date")).first()[0]
    return df.where(F.col("snapshot_date") == F.lit(last))


# ---------------------------------------------------------------- transformations (DataFrame en entrée, DataFrame en
# sortie)


def build_orders(orders, items, customers):
    from pyspark.sql import functions as F

    orders, items, customers = latest_snapshot(orders), latest_snapshot(items), latest_snapshot(customers)
    per_order = items.groupBy("order_id").agg(
        F.count(F.lit(1)).alias("line_count"), F.sum("quantity").cast("long").alias("units")
    )
    created_local = local("created_at")
    return (
        orders.alias("o")
        .join(per_order.alias("i"), F.col("o.id") == F.col("i.order_id"), "left")
        .join(customers.alias("c"), F.col("o.customer_id") == F.col("c.id"), "left")
        .select(
            F.col("o.id").cast("long").alias("order_id"),
            F.col("o.customer_id").cast("long").alias("customer_id"),
            F.col("c.email_hash").alias("customer_hash"),
            F.col("o.status").alias("status"),
            F.col("o.status").isin(REVENUE_STATUSES).alias("is_revenue"),
            F.col("o.total_cents").cast("long").alias("total_cents"),
            F.coalesce(F.col("i.line_count"), F.lit(0)).cast("int").alias("line_count"),
            F.coalesce(F.col("i.units"), F.lit(0)).cast("long").alias("units"),
            F.col("o.created_at").alias("created_at"),
            F.date_trunc("hour", created_local).alias("order_hour"),
            F.to_date(created_local).alias("order_date"),
        )
    )


def build_order_lines(items, curated_orders):
    from pyspark.sql import functions as F

    items = latest_snapshot(items).withColumn("order_id", F.col("order_id").cast("long"))
    header = curated_orders.select(
        F.col("order_id").alias("o_order_id"), "status", "is_revenue", "order_date"
    )  # une ligne sans sa commande (ne devrait pas arriver) est laissée de côté
    return items.join(header, items["order_id"] == header["o_order_id"]).select(
        "order_id",
        F.col("product_id").cast("long").alias("product_id"),
        F.col("quantity").cast("long").alias("quantity"),
        F.col("unit_price_cents").cast("long").alias("unit_price_cents"),
        (F.col("quantity") * F.col("unit_price_cents")).cast("long").alias("line_cents"),
        "status",
        "is_revenue",
        "order_date",
    )


def build_stock_daily(stock, warehouses):
    """Chaque jour qui a un snapshot garde son propre stock : l'historique de l'onglet logistique."""
    from pyspark.sql import functions as F

    w = warehouses.select(
        F.col("id").alias("warehouse_id"),
        F.col("name").alias("warehouse_name"),
        F.col("capacity_units").cast("long").alias("capacity_units"),
        F.col("snapshot_date").alias("w_date"),
    )
    return stock.join(
        w, (stock["warehouse_id"] == w["warehouse_id"]) & (stock["snapshot_date"] == w["w_date"]), "left"
    ).select(
        "snapshot_date",
        F.col("product_id").cast("long").alias("product_id"),
        stock["warehouse_id"].cast("long").alias("warehouse_id"),
        "warehouse_name",
        F.col("quantity").cast("long").alias("quantity"),
        "capacity_units",
    )


def build_sessions(clicks):
    """Une ligne par session_id. Panier abandonné : quelque chose ajouté, aucun passage en caisse commencé."""
    from pyspark.sql import functions as F

    def count_type(event_type):
        return F.sum(F.when(F.col("event_type") == event_type, 1).otherwise(0)).cast("int")

    sessions = clicks.groupBy("session_id").agg(
        F.max("customer_id").cast("long").alias("customer_id"),
        F.first("device", ignorenulls=True).alias("device"),
        F.min("occurred_at").alias("started_at"),
        F.max("occurred_at").alias("ended_at"),
        count_type("product_view").alias("product_views"),
        count_type("add_to_cart").alias("add_to_cart"),
        (count_type("checkout_started") > 0).alias("checkout_started"),
    )
    return sessions.withColumn("abandoned_cart", (F.col("add_to_cart") > 0) & ~F.col("checkout_started")).withColumn(
        "session_date", F.to_date(local("started_at"))
    )


def build_session_products(clicks):
    """Une ligne par (session, produit) que le visiteur a regardé ou ajouté au panier. Un visiteur qui compare des
    souris en ouvre
    plusieurs dans une session : le job consumption compte ces paires (vues communes) pour les recommandations."""
    from pyspark.sql import functions as F

    looked = clicks.where(F.col("product_id").isNotNull() & F.col("event_type").isin("product_view", "add_to_cart"))
    return (
        looked.groupBy("session_id", F.col("product_id").cast("long").alias("product_id"))
        .agg(
            F.count(F.lit(1)).cast("int").alias("views"),
            (F.sum((F.col("event_type") == "add_to_cart").cast("int")) > 0).alias("added_to_cart"),
            F.min("occurred_at").alias("first_seen_at"),
        )
        .withColumn("session_date", F.to_date(local("first_seen_at")))
    )


def build_shipments(events):
    from pyspark.sql import functions as F

    return events.select(
        "shipment_id",
        F.col("order_id").cast("long").alias("order_id"),
        F.col("warehouse_id").cast("long").alias("warehouse_id"),
        F.regexp_replace("event_type", "^shipment_", "").alias("step"),
        F.col("units").cast("long").alias("units"),
        "occurred_at",
        F.to_date(local("occurred_at")).alias("shipment_date"),
    )


def build_products(catalog):
    """État actuel du catalogue : le dernier snapshot en staging, une ligne par produit."""
    from pyspark.sql import functions as F

    catalog = latest_snapshot(catalog)
    return catalog.select(
        F.col("product_id").cast("long").alias("product_id"),
        "name",
        "category",
        "brand",
        "connection",
        F.col("price_cents").cast("long").alias("price_cents"),
        "status",
        (F.col("status") == "active").alias("is_active"),
        "weight_g",
        "dpi_max",
        "polling_rate_hz",
        "buttons",
        "sensor",
        "sensor_type",
        "grips",
        "tags",
        "attributes",
        "attribute_keys",
        "snapshot_date",
    )


# ---------------------------------------------------------------- IO


def main() -> None:
    from delta.tables import DeltaTable
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName("staging_to_curated").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    def staged(path):
        full = f"{STAGING}/{path}"
        return spark.read.format("delta").load(full) if DeltaTable.isDeltaTable(spark, full) else None

    def save(df, name):
        start = time.monotonic()
        df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").partitionBy(TABLES[name]).save(
            f"{CURATED}/{name}"
        )
        seconds = time.monotonic() - start
        rows = spark.read.format("delta").load(f"{CURATED}/{name}").count()
        print(f"curated {name}: {rows} rows in {seconds:.1f}s", flush=True)

    pg = {
        t: staged(f"postgres/{t}")
        for t in ["orders/orders", "orders/order_items", "orders/customers", "inventory/stock", "inventory/warehouses"]
    }
    missing = [t for t, df in pg.items() if df is None]
    if missing:
        raise SystemExit(f"not staged yet: {', '.join(missing)} (run make lake-extract then make lake-staging)")

    orders = build_orders(pg["orders/orders"], pg["orders/order_items"], pg["orders/customers"]).cache()
    save(orders, "orders")
    save(build_order_lines(pg["orders/order_items"], orders), "order_lines")
    save(build_stock_daily(pg["inventory/stock"], pg["inventory/warehouses"]), "stock_daily")

    built = 3
    clicks = staged("events/clicks")
    if clicks is not None:
        save(build_sessions(clicks), "sessions")
        save(build_session_products(clicks), "session_products")
        built += 2
    shipments = staged("events/shipments")
    if shipments is not None:
        save(build_shipments(shipments), "shipments")
        built += 1
    catalog = staged("mongo/catalog")
    if catalog is not None:
        save(build_products(catalog), "products")
        built += 1
    print(f"{built}/{len(TABLES)} curated tables built", flush=True)
    spark.stop()


if __name__ == "__main__":
    main()
