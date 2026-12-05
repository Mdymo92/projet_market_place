"""Spark batch: lake curated zone -> consumption zone, the tables the Dashboard API reads (volet 2).

  kpis_daily            one row per day: orders, revenue, average basket, failed payments, stockout rate,
                        sessions, conversion rate, abandoned carts (tab 1, GET /v1/dashboard/summary)
  orders_hourly         orders and revenue per hour (tab 1, GET /v1/dashboard/hourly-orders)
  warehouse_fill_daily  units, capacity, fill rate, near saturation, units shipped (tab 4)
  top_products_daily    10 best products of the day by revenue, with their name, category and brand (tab 1)
  sales_by_category_daily  units and revenue per day, category and brand: PostgreSQL order lines joined with
                        the MongoDB catalog (a product missing from the catalog counts as "inconnu")
Every amount stays in integer cents; rates are between 0 and 1. Rebuilt on every run, partitioned by day.

Run: make lake-consumption   (after make lake-curated)
"""

import time

CURATED = "s3a://curated"
CONSUMPTION = "s3a://consumption"
NEAR_SATURATION = 0.9  # same rule as the stock service (GET /v1/warehouses)
TOP_N = 10

TABLES = {
    "kpis_daily": "day",
    "orders_hourly": "day",
    "warehouse_fill_daily": "day",
    "top_products_daily": "day",
    "sales_by_category_daily": "day",
}
UNKNOWN = "inconnu"  # category and brand of a sold product the catalog does not know


# ---------------------------------------------------------------- transforms (DataFrame in, DataFrame out)


def orders_per_day(orders):
    from pyspark.sql import functions as F

    revenue = F.when(F.col("is_revenue"), F.col("total_cents")).otherwise(0)
    return orders.groupBy(F.col("order_date").alias("day")).agg(
        F.sum(F.col("is_revenue").cast("int")).cast("long").alias("orders"),
        F.sum(revenue).cast("long").alias("revenue_cents"),
        F.sum((F.col("status") == "payment_failed").cast("int")).cast("long").alias("failed_payments"),
        F.count(F.lit(1)).cast("long").alias("orders_placed"),  # every order, paid or not
    )


def stockout_per_day(stock_daily):
    from pyspark.sql import functions as F

    return stock_daily.groupBy(F.col("snapshot_date").alias("day")).agg(
        (F.sum((F.col("quantity") <= 0).cast("int")) / F.count(F.lit(1))).alias("stockout_rate")
    )


def sessions_per_day(sessions):
    from pyspark.sql import functions as F

    return sessions.groupBy(F.col("session_date").alias("day")).agg(
        F.count(F.lit(1)).cast("long").alias("sessions"),
        F.sum(F.col("checkout_started").cast("int")).cast("long").alias("checkouts"),
        F.sum(F.col("abandoned_cart").cast("int")).cast("long").alias("abandoned_carts"),
    )


def build_kpis_daily(orders, stock_daily, sessions=None):
    """Full outer join on the day: a day with sessions but no order still shows up, with 0 orders."""
    from pyspark.sql import functions as F

    kpis = orders_per_day(orders).join(stockout_per_day(stock_daily), "day", "full")
    if sessions is not None:
        kpis = kpis.join(sessions_per_day(sessions), "day", "full")
    else:
        kpis = kpis.select(
            "*", *[F.lit(None).cast("long").alias(c) for c in ("sessions", "checkouts", "abandoned_carts")]
        )
    for c in ("orders", "revenue_cents", "failed_payments", "orders_placed"):
        kpis = kpis.withColumn(c, F.coalesce(F.col(c), F.lit(0)).cast("long"))
    basket = F.when(F.col("orders") > 0, F.round(F.col("revenue_cents") / F.col("orders"))).otherwise(0)
    conversion = F.when(F.col("sessions") > 0, F.col("checkouts") / F.col("sessions"))
    return kpis.select(
        "day",
        "orders",
        "orders_placed",
        "revenue_cents",
        basket.cast("long").alias("average_basket_cents"),
        "failed_payments",
        "stockout_rate",
        "sessions",
        conversion.alias("conversion_rate"),
        "abandoned_carts",
        F.current_timestamp().alias("computed_at"),
    )


def build_orders_hourly(orders):
    from pyspark.sql import functions as F

    revenue = F.when(F.col("is_revenue"), F.col("total_cents")).otherwise(0)
    return orders.groupBy(F.col("order_hour").alias("hour"), F.col("order_date").alias("day")).agg(
        F.sum(F.col("is_revenue").cast("int")).cast("long").alias("orders"),
        F.sum(revenue).cast("long").alias("revenue_cents"),
    )


def build_warehouse_fill_daily(stock_daily, shipments=None):
    from pyspark.sql import functions as F

    fill = stock_daily.groupBy(
        F.col("snapshot_date").alias("day"), "warehouse_id", F.col("warehouse_name").alias("warehouse")
    ).agg(F.sum("quantity").cast("long").alias("units"), F.max("capacity_units").cast("long").alias("capacity_units"))
    fill = fill.withColumn("fill_rate", F.col("units") / F.col("capacity_units")).withColumn(
        "near_saturation", F.col("fill_rate") > NEAR_SATURATION
    )
    if shipments is None:
        return fill.withColumn("units_shipped", F.lit(0).cast("long"))
    shipped = (
        shipments.where(F.col("step") == "shipped")
        .groupBy(F.col("shipment_date").alias("day"), "warehouse_id")
        .agg(F.sum("units").cast("long").alias("units_shipped"))
    )
    return fill.join(shipped, ["day", "warehouse_id"], "left").withColumn(
        "units_shipped", F.coalesce(F.col("units_shipped"), F.lit(0)).cast("long")
    )


def build_top_products_daily(order_lines, products=None, top_n: int = TOP_N):
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    per_product = (
        order_lines.where(F.col("is_revenue"))
        .groupBy(F.col("order_date").alias("day"), "product_id")
        .agg(F.sum("quantity").cast("long").alias("units"), F.sum("line_cents").cast("long").alias("revenue_cents"))
    )
    best = Window.partitionBy("day").orderBy(F.desc("revenue_cents"), F.desc("units"), "product_id")
    top = per_product.withColumn("rank", F.row_number().over(best)).where(F.col("rank") <= top_n)
    if products is None:
        return top.select("*", *[F.lit(None).cast("string").alias(c) for c in ("product_name", "category", "brand")])
    names = products.select("product_id", F.col("name").alias("product_name"), "category", "brand")
    return top.join(names, "product_id", "left")


def with_catalog(order_lines, products):
    """Order lines (PostgreSQL) + category and brand (MongoDB). A line keeps its place when the
    product is not in the catalog: it counts under UNKNOWN, so revenue totals stay equal."""
    from pyspark.sql import functions as F

    catalog = products.select("product_id", "category", "brand", F.lit(True).alias("_in_catalog"))
    return (
        order_lines.join(catalog, "product_id", "left")
        .withColumn("in_catalog", F.coalesce(F.col("_in_catalog"), F.lit(False)))
        .withColumn("category", F.coalesce(F.col("category"), F.lit(UNKNOWN)))
        .withColumn("brand", F.coalesce(F.col("brand"), F.lit(UNKNOWN)))
        .drop("_in_catalog")
    )


def build_sales_by_category_daily(order_lines, products):
    from pyspark.sql import functions as F

    lines = with_catalog(order_lines.where(F.col("is_revenue")), products)
    return lines.groupBy(F.col("order_date").alias("day"), "category", "brand").agg(
        F.countDistinct("order_id").cast("long").alias("orders"),
        F.countDistinct("product_id").cast("long").alias("products"),
        F.sum("quantity").cast("long").alias("units"),
        F.sum("line_cents").cast("long").alias("revenue_cents"),
    )


# ---------------------------------------------------------------- IO


def main() -> None:
    from delta.tables import DeltaTable
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName("curated_to_consumption").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    def curated(name):
        path = f"{CURATED}/{name}"
        return spark.read.format("delta").load(path) if DeltaTable.isDeltaTable(spark, path) else None

    def save(df, name):
        start = time.monotonic()
        df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").partitionBy(TABLES[name]).save(
            f"{CONSUMPTION}/{name}"
        )
        seconds = time.monotonic() - start
        rows = spark.read.format("delta").load(f"{CONSUMPTION}/{name}").count()
        print(f"consumption {name}: {rows} rows in {seconds:.1f}s", flush=True)

    orders, lines, stock = curated("orders"), curated("order_lines"), curated("stock_daily")
    if orders is None or lines is None or stock is None:
        raise SystemExit("curated tables missing (run make lake-curated first)")
    sessions, shipments, products = curated("sessions"), curated("shipments"), curated("products")

    save(build_kpis_daily(orders, stock, sessions), "kpis_daily")
    totals = (
        spark.read.format("delta")
        .load(f"{CONSUMPTION}/kpis_daily")
        .selectExpr("sum(orders) AS orders", "sum(orders_placed) AS placed", "sum(revenue_cents) AS revenue")
        .first()
    )
    # the smoke test compares these totals with PostgreSQL
    print(
        f"kpis_daily totals: orders {totals.orders}, placed {totals.placed}, revenue_cents {totals.revenue}", flush=True
    )
    save(build_orders_hourly(orders), "orders_hourly")
    save(build_warehouse_fill_daily(stock, shipments), "warehouse_fill_daily")
    save(build_top_products_daily(lines, products), "top_products_daily")
    built = len(TABLES) - 1
    if products is not None:
        # integrity across the two sources: every product sold should be in the catalog
        unknown = with_catalog(lines, products).where("NOT in_catalog").select("product_id").distinct().count()
        print(f"order lines vs catalog: {unknown} sold products missing from MongoDB", flush=True)
        save(build_sales_by_category_daily(lines, products), "sales_by_category_daily")
        built += 1
    else:
        print("skipped sales_by_category_daily: no curated/products (make lake-extract-catalog)", flush=True)
    print(f"{built}/{len(TABLES)} consumption tables built", flush=True)
    spark.stop()


if __name__ == "__main__":
    main()
