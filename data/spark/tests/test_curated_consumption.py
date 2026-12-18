"""staging -> curated -> consumption sur un Spark local, avec des nombres calculés à la main.

Jour 1 (2026-12-01, heure de Paris) :
  commande 1  paid       2 x 1000 + 1 x 500 = 2500   client 36
  commande 2  delivered  1 x 4000           = 4000   client 7
  commande 3  payment_failed                 = 9000   (pas du chiffre d'affaires)
  commande 4  passée à 23:30 UTC le 11-30 = 00:30 à Paris le 12-01 : compte le 12-01
Stock jour 1 : Paris 90 + 10 unités pour 100 de capacité (remplissage 1.0), Lyon 0 + 20 unités pour 100 (remplissage
0.2)
"""

from datetime import date, datetime

import pytest

from conftest import load_job

cur = load_job("staging_to_curated")
con = load_job("curated_to_consumption")
D1, D0 = date(2026, 12, 1), date(2026, 11, 30)


@pytest.fixture(scope="module")
def staged(spark):
    orders = spark.createDataFrame(
        [
            (1, 36, "paid", 2500, datetime(2026, 12, 1, 9, 15), D1),
            (2, 7, "delivered", 4000, datetime(2026, 12, 1, 9, 45), D1),
            (3, 7, "payment_failed", 9000, datetime(2026, 12, 1, 14, 0), D1),
            (4, 36, "preparing", 1000, datetime(2026, 11, 30, 23, 30), D1),
            (1, 36, "pending", 2500, datetime(2026, 12, 1, 9, 15), D0),  # snapshot plus ancien : ignoré
        ],
        "id long, customer_id int, status string, total_cents int, created_at timestamp, snapshot_date date",
    )
    items = spark.createDataFrame(
        [(1, 1, 2, 1000, D1), (1, 2, 1, 500, D1), (2, 3, 1, 4000, D1), (3, 1, 9, 1000, D1), (4, 4, 1, 1000, D1)],
        "order_id long, product_id int, quantity int, unit_price_cents int, snapshot_date date",
    )
    customers = spark.createDataFrame([(36, "h36", D1), (7, "h7", D1)], "id int, email_hash string, snapshot_date date")
    warehouses = spark.createDataFrame(
        [(1, "Paris", 100, D1), (2, "Lyon", 100, D1)], "id int, name string, capacity_units int, snapshot_date date"
    )
    stock = spark.createDataFrame(
        [(1, 1, 90, D1), (2, 1, 10, D1), (1, 2, 0, D1), (2, 2, 20, D1)],
        "product_id int, warehouse_id int, quantity int, snapshot_date date",
    )
    t = datetime(2026, 12, 1, 10, 0)
    clicks = spark.createDataFrame(
        [
            ("s1", "product_view", 36, "mobile", t),
            ("s1", "add_to_cart", 36, "mobile", t),
            ("s1", "checkout_started", 36, "mobile", t),
            ("s2", "add_to_cart", None, "desktop", t),  # panier abandonné
            ("s3", "product_view", None, "tablet", t),
            ("s4", "product_view", None, "tablet", t),
        ],
        "session_id string, event_type string, customer_id long, device string, occurred_at timestamp",
    )
    shipments = spark.createDataFrame(
        [
            ("a", 1, 1, "shipment_shipped", 3, t),
            ("b", 2, 1, "shipment_prepared", 5, t),
            ("c", 3, 2, "shipment_shipped", 2, t),
        ],
        "shipment_id string, order_id long, warehouse_id long, event_type string, units long, occurred_at timestamp",
    )
    return {
        "orders": orders,
        "items": items,
        "customers": customers,
        "warehouses": warehouses,
        "stock": stock,
        "clicks": clicks,
        "shipments": shipments,
    }


@pytest.fixture(scope="module")
def curated(staged):
    orders = cur.build_orders(staged["orders"], staged["items"], staged["customers"]).cache()
    return {
        "orders": orders,
        "lines": cur.build_order_lines(staged["items"], orders),
        "stock": cur.build_stock_daily(staged["stock"], staged["warehouses"]),
        "sessions": cur.build_sessions(staged["clicks"]),
        "shipments": cur.build_shipments(staged["shipments"]),
    }


def test_curated_orders_use_the_latest_snapshot_and_paris_days(curated):
    rows = {r.order_id: r for r in curated["orders"].collect()}
    assert rows[1].status == "paid" and rows[1].units == 3 and rows[1].customer_hash == "h36"
    assert rows[3].is_revenue is False
    assert rows[4].order_date == D1  # 23:30 UTC le 11-30 est 00:30 à Paris le 12-01
    assert rows[1].order_hour == datetime(2026, 12, 1, 10, 0)  # 09:15 UTC -> 10:00 Paris


def test_curated_lines_carry_their_amount(curated):
    lines = {(r.order_id, r.product_id): r.line_cents for r in curated["lines"].collect()}
    assert lines[(1, 1)] == 2000 and lines[(1, 2)] == 500


def test_sessions_and_abandoned_carts(curated):
    s = {r.session_id: r for r in curated["sessions"].collect()}
    assert s["s1"].checkout_started and not s["s1"].abandoned_cart
    assert s["s2"].abandoned_cart
    assert s["s3"].product_views == 1 and not s["s3"].abandoned_cart


def test_kpis_daily(curated):
    k = con.build_kpis_daily(curated["orders"], curated["stock"], curated["sessions"]).where(f"day = '{D1}'").first()
    assert k.orders == 3  # paid, delivered, preparing
    assert k.orders_placed == 4
    assert k.revenue_cents == 2500 + 4000 + 1000
    assert k.average_basket_cents == 2500  # 7500 / 3
    assert k.failed_payments == 1
    assert k.stockout_rate == 0.25  # 1 ligne à 0 sur 4
    assert k.sessions == 4 and k.abandoned_carts == 1
    assert k.conversion_rate == 0.25  # 1 passage en caisse / 4 sessions


def test_kpis_without_click_data(curated):
    k = con.build_kpis_daily(curated["orders"], curated["stock"]).where(f"day = '{D1}'").first()
    assert k.orders == 3 and k.sessions is None and k.conversion_rate is None


def test_orders_hourly(curated):
    hours = {r.hour: (r.orders, r.revenue_cents) for r in con.build_orders_hourly(curated["orders"]).collect()}
    assert hours[datetime(2026, 12, 1, 10, 0)] == (2, 6500)  # commandes 1 et 2
    assert hours[datetime(2026, 12, 1, 15, 0)] == (0, 0)  # le paiement échoué


def test_warehouse_fill_and_saturation(curated):
    w = {r.warehouse: r for r in con.build_warehouse_fill_daily(curated["stock"], curated["shipments"]).collect()}
    assert w["Paris"].units == 100 and w["Paris"].fill_rate == 1.0 and w["Paris"].near_saturation
    assert w["Lyon"].fill_rate == 0.2 and not w["Lyon"].near_saturation
    assert w["Paris"].units_shipped == 3  # l'expédition préparée ne compte pas
    assert w["Lyon"].units_shipped == 2


def test_top_products_only_count_revenue(curated):
    top = con.build_top_products_daily(curated["lines"], top_n=2).orderBy("rank").collect()
    # commande 3 (échouée) laissée de côté
    assert [(r.product_id, r.revenue_cents) for r in top] == [(3, 4000), (1, 2000)]
