"""La logique de streaming sur des DataFrames statiques (les mêmes fonctions que lancent les requêtes de streaming),
sur un Spark local."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from conftest import load_job

job = load_job("streaming_alerts")
T = datetime(2026, 12, 2, 10, 0, 0)
ALERT_SCHEMA = json.loads((Path(__file__).resolve().parents[3] / "contracts/events/alert.json").read_text())
FLAT = "topic string, event_type string, occurred_at timestamp, kafka_ts timestamp, " + ", ".join(
    f"{c} {t}" for c, t in job.COLUMNS.items()
)


def ev(topic, event_type, at, **cols):
    row = {c: None for c in job.COLUMNS} | cols
    return (topic, event_type, at, at + timedelta(milliseconds=40), *row.values())


@pytest.fixture
def events(spark):
    def make(rows):
        return spark.createDataFrame(rows, FLAT)

    return make


def test_flatten_reads_kafka_rows_with_the_contract(spark):
    value = json.dumps(
        {
            "event_id": "e1",
            "event_type": "add_to_cart",
            "occurred_at": "2026-12-02T10:00:00Z",
            "producer": "g",
            "payload": {"session_id": "s1", "customer_id": 36, "product_id": 7, "page": "/p/7", "device": "mobile"},
        }
    )
    kafka = spark.createDataFrame(
        [("clicks", bytearray(value.encode()), T), ("clicks", bytearray(b"{broken"), T)],
        "topic string, value binary, timestamp timestamp",
    )
    rows = job.flatten(kafka, "clicks", job.load_contract("click")).collect()
    assert len(rows) == 1  # le message cassé est ignoré, ce n'est pas un crash du flux
    assert (rows[0].session_id, rows[0].customer_id, rows[0].product_id) == ("s1", 36, 7)
    assert rows[0].warehouse_id is None


def test_kpis_per_minute(events):
    rows = [
        ev("clicks", "product_view", T),
        ev("clicks", "add_to_cart", T + timedelta(seconds=5)),
        ev("clicks", "checkout_started", T + timedelta(seconds=10)),
        ev("orders", "order_paid", T + timedelta(seconds=20), total_cents=5999),
        ev("payments", "payment_failed", T + timedelta(seconds=30)),
        ev("clicks", "product_view", T + timedelta(minutes=1, seconds=1)),
    ]
    k = {r.window_start: r for r in job.kpis_per_minute(events(rows)).collect()}
    first = k[T]
    assert (first.product_views, first.add_to_cart, first.checkouts, first.revenue_cents) == (1, 1, 1, 5999)
    assert (first.payments, first.payments_failed, first.events) == (1, 1, 5)
    assert first.avg_ingest_latency_ms == 40.0
    assert k[T + timedelta(minutes=1)].product_views == 1


def test_order_spike_and_payment_failure_alerts(spark, events):
    rows = [ev("clicks", "checkout_started", T + timedelta(seconds=i)) for i in range(4)]
    rows += [ev("payments", "payment_failed", T)] * 3 + [ev("payments", "payment_succeeded", T)] * 2
    alerts = {a.type: a for a in job.window_alerts(job.kpis_per_minute(events(rows)), spike_per_min=3).collect()}
    assert alerts["order_spike"].alert_id == "order_spike:2026-12-02T10:00"
    assert alerts["order_spike"].severity == "warning"  # 4 > 3 mais pas > 6
    assert alerts["payment_failure"].message == "60 % des paiements ont échoué en une minute (3 sur 5)"
    assert alerts["order_spike"].message == "4 passages en caisse et commandes en une minute (seuil 3)"
    calm = job.window_alerts(job.kpis_per_minute(events(rows[:3])), spike_per_min=3).collect()
    assert calm == []  # 3 passages en caisse n'est pas au-dessus de 3, et aucun paiement


def test_abandoned_cart_only_for_identified_customers(events):
    rows = [
        ev("clicks", "add_to_cart", T, session_id="known", customer_id=36),
        ev("clicks", "add_to_cart", T, session_id="anonymous"),
        ev("clicks", "add_to_cart", T, session_id="bought", customer_id=7),
        ev("clicks", "checkout_started", T + timedelta(seconds=30), session_id="bought", customer_id=7),
        ev("clicks", "product_view", T, session_id="window_shopping", customer_id=9),
    ]
    alerts = job.abandoned_cart_alerts(job.sessions(events(rows))).collect()
    assert [a.alert_id for a in alerts] == ["abandoned_cart:known"]
    assert json.loads(alerts[0].context) == {"customer_id": 36, "session_id": "known", "items": 1}
    assert alerts[0].message == "Le client 36 a laissé 1 produit(s) dans son panier"


def test_low_stock_alerts_and_hourly_dedup_id(events):
    rows = [
        ev("inventory", "stock_reserved", T, product_id=5, warehouse_id=3, delta=-1, quantity_after=0),
        ev("inventory", "stock_reserved", T, product_id=6, warehouse_id=1, delta=-1, quantity_after=4),
        ev("inventory", "stock_reserved", T, product_id=7, warehouse_id=1, delta=-1, quantity_after=40),
    ]
    alerts = {a.alert_id: a for a in job.low_stock_alerts(events(rows), threshold=5).collect()}
    assert set(alerts) == {"low_stock:5:3:2026-12-02T10", "low_stock:6:1:2026-12-02T10"}
    assert alerts["low_stock:5:3:2026-12-02T10"].severity == "critical"
    assert alerts["low_stock:5:3:2026-12-02T10"].message == "Produit 5 : rupture de stock dans l'entrepôt 3"


def test_warehouse_saturation_follows_the_running_stock(spark, events):
    from pyspark.sql import functions as F

    base = spark.createDataFrame(
        [(1, "Paris", 1000, 850), (3, "Marseille", 100, 93)],
        "warehouse_id long, name string, capacity_units long, stored_units long",
    )
    start = {a.alert_id for a in job.warehouse_alerts(base, F.lit(T)).collect()}
    assert start == {"warehouse_saturation:3:2026-12-02"}  # 93 % au démarrage
    assert job.warehouse_alerts(base, F.lit(T)).first().message == "Marseille est plein à 93 %"
    moves = events([ev("inventory", "stock_adjusted", T, warehouse_id=1, delta=60, product_id=1, quantity_after=70)])
    after = job.apply_deltas(base, moves)
    assert {r.warehouse_id: r.stored_units for r in after.collect()} == {1: 910, 3: 93}
    assert "warehouse_saturation:1:2026-12-02" in {a.alert_id for a in job.warehouse_alerts(after, F.lit(T)).collect()}


def test_alert_messages_follow_the_contract(spark, events):
    import jsonschema
    from pyspark.sql import functions as F

    base = spark.createDataFrame(
        [(3, "Marseille", 100, 99)], "warehouse_id long, name string, capacity_units long, stored_units long"
    )
    rows = [ev("clicks", "add_to_cart", T, session_id="s", customer_id=1)]
    alerts = job.warehouse_alerts(base, F.lit(T)).unionByName(job.abandoned_cart_alerts(job.sessions(events(rows))))
    records = job.to_alert_event(alerts).collect()
    assert len(records) == 2
    for r in records:
        message = json.loads(r.value)
        jsonschema.validate(message, ALERT_SCHEMA)
        assert r.key == message["payload"]["alert_id"]


def test_alerts_are_saved_by_one_query_at_a_time():
    """Les trois requêtes appellent save_alerts depuis des threads parallèles ; deux MERGE Delta en même temps sur la
    table des alertes
    échouent avec ConcurrentAppendException et arrêtent le job. Pas besoin de Spark : seule la sérialisation est
    vérifiée."""
    import threading
    import time

    inside, most = [0], [0]

    @job.one_at_a_time
    def save(_):
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        time.sleep(0.02)
        inside[0] -= 1

    threads = [threading.Thread(target=save, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert most[0] == 1
    assert job.save_alerts.__wrapped__  # le vrai save_alerts passe par là


def test_only_alerts_never_stored_are_kept():
    """save_alerts compare les alertes d'un micro-batch aux ids gardés dans le driver, pas à toute la table
    (la relire à chaque sauvegarde faisait durer chaque micro-batch 40 à 85 s sur un portable)."""
    from collections import namedtuple

    row = namedtuple("Row", "alert_id n")
    rows = [row("a", 1), row("known", 2), row("b", 3), row("a", 4)]
    fresh = job.new_alert_rows(rows, {"known"})
    assert [(r.alert_id, r.n) for r in fresh] == [("a", 1), ("b", 3)]
    assert job.new_alert_rows([], {"known"}) == []
