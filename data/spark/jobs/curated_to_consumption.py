"""Spark batch: lake curated zone -> consumption zone, the tables the Dashboard API reads (volet 2).

  kpis_daily            one row per day: orders, revenue, average basket, failed payments, stockout rate,
                        sessions, conversion rate, abandoned carts (tab 1, GET /v1/dashboard/summary)
  orders_hourly         orders and revenue per hour (tab 1, GET /v1/dashboard/hourly-orders)
  warehouse_fill_daily  units, capacity, fill rate, near saturation, units shipped (tab 4)
  top_products_daily    10 best products of the day by revenue, with their name, category and brand (tab 1)
  sales_by_category_daily  units and revenue per day, category and brand: PostgreSQL order lines joined with
                        the MongoDB catalog (a product missing from the catalog counts as "inconnu")
  product_similarity    "souris similaires": for each product, the SIMILAR_TOP_N active products most like it,
                        a blend of the specs (MongoDB), the co-views (clicks, Kafka) and the co-purchases
                        (PostgreSQL order lines) of the last RECO_WINDOW_DAYS days; each with its reasons
Every amount stays in integer cents; rates are between 0 and 1. Rebuilt on every run, partitioned by day.

Run: make lake-consumption   (after make lake-curated)
"""

import datetime
import os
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
    "product_similarity": "day",
}
UNKNOWN = "inconnu"  # category and brand of a sold product the catalog does not know
LAKE_TZ = os.getenv("LAKE_TZ", "Europe/Paris")

# "souris similaires" (docs/recommandations.md)
SIMILAR_TOP_N = 6
RECO_WINDOW_DAYS = 30  # behaviour older than this no longer counts
MIN_TOGETHER = 2  # a pair seen together in a single session (or order) is chance, not a signal
BLEND = {"specs": 0.6, "views": 0.25, "purchases": 0.15}  # sums to 1: the final score stays between 0 and 1
# weight of each spec in spec_score; a spec missing on either side is left out of the average
SPEC_WEIGHTS = {
    "weight": 0.25,
    "brand": 0.15,
    "connection": 0.15,
    "grips": 0.15,
    "price": 0.15,
    "dpi": 0.10,
    "polling": 0.05,
}
CLOSE_WEIGHT_G = 10  # reasons shown to the customer
CLOSE_PRICE = 0.2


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


def spec_similarity(products):
    """Every pair (product, other active product) with a 0..1 score from the typed specs of the catalog.

    Each spec gives a 0..1 closeness (same brand = 1; weight 40 g apart or more = 0; ...), and spec_score is their
    weighted average over the specs both products have. Archived products are never recommended."""
    from pyspark.sql import functions as F

    cols = [
        "product_id",
        "name",
        "brand",
        "connection",
        "weight_g",
        "dpi_max",
        "polling_rate_hz",
        "grips",
        "price_cents",
    ]
    a = products.select(*[F.col(c).alias(f"a_{c}") for c in cols])
    b = products.where(F.col("is_active")).select(*[F.col(c).alias(f"b_{c}") for c in cols])
    pairs = a.crossJoin(b).where(F.col("a_product_id") != F.col("b_product_id"))

    def close(column, scale):
        # greatest() skips nulls: test them first, or a missing spec would count as "far apart"
        known = F.col(f"a_{column}").isNotNull() & F.col(f"b_{column}").isNotNull()
        return F.when(known, F.greatest(F.lit(0.0), 1 - F.abs(F.col(f"a_{column}") - F.col(f"b_{column}")) / scale))

    def same(column):
        return (F.lower(F.col(f"a_{column}")) == F.lower(F.col(f"b_{column}"))).cast("double")

    both_grips = (F.size("a_grips") > 0) & (F.size("b_grips") > 0)
    common_grips = F.size(F.array_intersect("a_grips", "b_grips"))
    parts = {
        "weight": close("weight_g", 40.0),
        "brand": same("brand"),
        "connection": same("connection"),
        "grips": F.when(both_grips, common_grips / F.size(F.array_union("a_grips", "b_grips"))),
        "price": 1
        - F.abs(F.col("a_price_cents") - F.col("b_price_cents")) / F.greatest("a_price_cents", "b_price_cents"),
        "dpi": close("dpi_max", 20000.0),
        "polling": close("polling_rate_hz", 8000.0),
    }
    total, weights = F.lit(0.0), F.lit(0.0)
    for name, value in parts.items():
        total = total + F.coalesce(value * SPEC_WEIGHTS[name], F.lit(0.0))
        weights = weights + F.when(value.isNotNull(), SPEC_WEIGHTS[name]).otherwise(0.0)
    reasons = F.array(
        F.when(parts["brand"] == 1, F.lit("même marque")),
        F.when(parts["connection"] == 1, F.lit("même connexion")),
        F.when(F.abs(F.col("a_weight_g") - F.col("b_weight_g")) <= CLOSE_WEIGHT_G, F.lit("poids proche")),
        F.when(both_grips & (common_grips > 0), F.lit("même prise en main")),
        F.when(parts["price"] >= 1 - CLOSE_PRICE, F.lit("prix proche")),
    )
    return pairs.select(
        F.col("a_product_id").alias("product_id"),
        F.col("b_product_id").alias("similar_product_id"),
        F.col("b_name").alias("similar_name"),
        F.col("b_brand").alias("similar_brand"),
        F.col("b_price_cents").alias("similar_price_cents"),
        F.when(weights > 0, total / weights).otherwise(0.0).alias("spec_score"),
        reasons.alias("spec_reasons"),
    )


def co_occurrence(baskets, basket_col: str, min_together: int = MIN_TOGETHER):
    """Pairs of products found in the same basket (a session, an order) at least `min_together` times.

    together = baskets holding both; cosine = together / sqrt(baskets of A x baskets of B), so a best seller is not
    "similar" to everything; score = cosine / the best cosine of A, between 0 and 1 (1 = A's strongest pair)."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    items = baskets.select(F.col(basket_col).alias("basket"), "product_id").distinct()
    sizes = items.groupBy("product_id").agg(F.count(F.lit(1)).alias("n"))
    x, y = items.alias("x"), items.alias("y")
    pairs = (
        x.join(y, (F.col("x.basket") == F.col("y.basket")) & (F.col("x.product_id") != F.col("y.product_id")))
        .groupBy(F.col("x.product_id").alias("product_id"), F.col("y.product_id").alias("similar_product_id"))
        .agg(F.count(F.lit(1)).cast("long").alias("together"))
        .where(F.col("together") >= min_together)
    )
    na = sizes.select("product_id", F.col("n").alias("n_a"))
    nb = sizes.select(F.col("product_id").alias("similar_product_id"), F.col("n").alias("n_b"))
    cosine = (
        pairs.join(na, "product_id")
        .join(nb, "similar_product_id")
        .withColumn("cosine", F.col("together") / F.sqrt(F.col("n_a") * F.col("n_b")))
    )
    best = F.max("cosine").over(Window.partitionBy("product_id"))
    return cosine.select("product_id", "similar_product_id", "together", (F.col("cosine") / best).alias("score"))


def build_product_similarity(products, session_products=None, order_lines=None, since=None, top_n: int = SIMILAR_TOP_N):
    """For each product, its top_n most similar active products. score = BLEND of the spec, co-view and
    co-purchase scores (0..1). Without behaviour data (lake just started) the specs alone rank them.
    `since`: first day of behaviour counted (RECO_WINDOW_DAYS ago in main)."""
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    pairs = spec_similarity(products)
    if session_products is not None:
        views = session_products if since is None else session_products.where(F.col("session_date") >= F.lit(since))
        co = co_occurrence(views, "session_id").select(
            "product_id", "similar_product_id", F.col("together").alias("co_views"), F.col("score").alias("view_score")
        )
        pairs = pairs.join(co, ["product_id", "similar_product_id"], "left")
    else:
        pairs = pairs.withColumn("co_views", F.lit(None).cast("long")).withColumn(
            "view_score", F.lit(None).cast("double")
        )
    if order_lines is not None:
        bought = order_lines.where(F.col("is_revenue"))
        if since is not None:
            bought = bought.where(F.col("order_date") >= F.lit(since))
        co = co_occurrence(bought, "order_id").select(
            "product_id",
            "similar_product_id",
            F.col("together").alias("co_purchases"),
            F.col("score").alias("purchase_score"),
        )
        pairs = pairs.join(co, ["product_id", "similar_product_id"], "left")
    else:
        pairs = pairs.withColumn("co_purchases", F.lit(None).cast("long")).withColumn(
            "purchase_score", F.lit(None).cast("double")
        )
    pairs = pairs.fillna(0, ["co_views", "co_purchases", "view_score", "purchase_score"])
    score = (
        F.col("spec_score") * BLEND["specs"]
        + F.col("view_score") * BLEND["views"]
        + F.col("purchase_score") * BLEND["purchases"]
    )
    reasons = F.concat(
        "spec_reasons",
        F.array(
            F.when(F.col("co_views") > 0, F.format_string("vues ensemble dans %d sessions", F.col("co_views"))),
            F.when(F.col("co_purchases") > 0, F.format_string("achetées ensemble %d fois", F.col("co_purchases"))),
        ),
    )
    best = Window.partitionBy("product_id").orderBy(F.desc("score"), "similar_product_id")
    top = pairs.withColumn("score", score).withColumn("rank", F.row_number().over(best)).where(F.col("rank") <= top_n)
    return top.select(
        F.to_date(F.from_utc_timestamp(F.current_timestamp(), LAKE_TZ)).alias("day"),
        F.col("product_id").cast("long").alias("product_id"),
        "rank",
        F.col("similar_product_id").cast("long").alias("similar_product_id"),
        "similar_name",
        "similar_brand",
        F.col("similar_price_cents").cast("long").alias("similar_price_cents"),
        F.round("score", 4).alias("score"),
        F.round("spec_score", 4).alias("spec_score"),
        F.round("view_score", 4).alias("view_score"),
        F.round("purchase_score", 4).alias("purchase_score"),
        F.col("co_views").cast("long").alias("co_views"),
        F.col("co_purchases").cast("long").alias("co_purchases"),
        F.array_compact(reasons).alias("reasons"),
        F.current_timestamp().alias("computed_at"),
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
    session_products = curated("session_products")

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
    built = len(TABLES) - 2
    if products is not None:
        # integrity across the two sources: every product sold should be in the catalog
        unknown = with_catalog(lines, products).where("NOT in_catalog").select("product_id").distinct().count()
        print(f"order lines vs catalog: {unknown} sold products missing from MongoDB", flush=True)
        save(build_sales_by_category_daily(lines, products), "sales_by_category_daily")
        since = datetime.date.today() - datetime.timedelta(days=RECO_WINDOW_DAYS)
        save(build_product_similarity(products, session_products, lines, since), "product_similarity")
        built += 2
        reco = spark.read.format("delta").load(f"{CONSUMPTION}/product_similarity")
        stats = reco.selectExpr(
            "count(DISTINCT product_id) AS products", "avg(score) AS score", "sum(int(co_views > 0)) AS with_views"
        ).first()
        print(
            f"product_similarity: {stats.products} products, average score {stats.score or 0:.2f}, "
            f"{stats.with_views} pairs backed by co-views",
            flush=True,
        )
    else:
        print(
            "skipped sales_by_category_daily, product_similarity: no curated/products (make lake-extract-catalog)",
            flush=True,
        )
    print(f"{built}/{len(TABLES)} consumption tables built", flush=True)
    spark.stop()


if __name__ == "__main__":
    main()
