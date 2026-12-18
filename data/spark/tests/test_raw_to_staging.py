"""raw -> staging sur un Spark local : ces tests échouent si un contrôle, le dédoublonnage ou le hash est retiré."""

import json
from datetime import date, datetime

import pytest

from conftest import load_job

job = load_job("raw_to_staging")
T0 = datetime(2026, 12, 1, 10, 0, 0)
RAW_EVENT_COLUMNS = (
    "topic string, kafka_partition int, kafka_offset long, kafka_ts timestamp, key string, "
    "value string, event_id string, ingested_at timestamp, ingest_date date"
)


def event(event_id="e1", event_type="order_created", occurred_at="2026-12-01T09:59:00+00:00", **payload):
    body = {"order_id": 1, "customer_id": 36, "status": "pending", "total_cents": 5999, "items": [{"product_id": 1}]}
    body.update(payload)
    return json.dumps(
        {
            "event_id": event_id,
            "event_type": event_type,
            "occurred_at": occurred_at,
            "producer": "test",
            "payload": body,
        }
    )


def raw_events(spark, values, topic="orders"):
    rows = [(topic, 0, i, T0, None, v, None, T0, date(2026, 12, 1)) for i, v in enumerate(values)]
    return spark.createDataFrame(rows, RAW_EVENT_COLUMNS)


@pytest.fixture(scope="module")
def order_contract():
    return job.load_contract("order")


def test_contract_drives_the_schema_and_checks(order_contract):
    names = {f.name for f in order_contract.fields}
    assert {"order_id", "customer_id", "status", "total_cents", "items"} <= names
    checks = job.event_checks(order_contract, "orders")
    assert "missing_order_id" in checks and "unknown_event_type" in checks and "negative_total" in checks
    assert all(c in job.TOPIC_CONTRACTS.values() for c in ["click", "stock_changed"])


def test_valid_event_is_typed(spark, order_contract):
    staged, quarantine = job.stage_events(raw_events(spark, [event()]), order_contract, "orders")
    row = staged.collect()[0]
    assert quarantine.count() == 0
    assert row.order_id == 1 and row.total_cents == 5999
    assert row.occurred_at == datetime(2026, 12, 1, 9, 59) and row.event_date == date(2026, 12, 1)
    assert json.loads(row["items"]) == [{"product_id": 1}]  # tableaux gardés en texte JSON


def test_duplicates_are_dropped_keeping_the_first(spark, order_contract):
    values = [event("e1"), event("e1", total_cents=1), event("e2")]
    staged, _ = job.stage_events(raw_events(spark, values), order_contract, "orders")
    rows = {r.event_id: r for r in staged.collect()}
    assert sorted(rows) == ["e1", "e2"]
    assert rows["e1"].total_cents == 5999  # l'offset 0 l'emporte sur la copie suivante


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("{not json", "invalid_json"),
        (event(event_type="order_shipped"), "unknown_event_type"),
        (event(occurred_at="yesterday"), "bad_occurred_at"),
        (event(order_id=None), "missing_order_id"),
        (event(total_cents=-5), "negative_total"),
        (event(event_id=None), "missing_event_id"),
    ],
)
def test_bad_events_go_to_quarantine_with_the_reason(spark, order_contract, value, reason):
    staged, quarantine = job.stage_events(raw_events(spark, [value, event("ok")]), order_contract, "orders")
    assert [r.event_id for r in staged.collect()] == ["ok"]
    bad = quarantine.collect()
    assert len(bad) == 1 and reason in bad[0].reasons
    assert bad[0].value == value  # le texte brut est gardé pour le rejouer une fois corrigé


def test_contract_minimum_and_enum_are_checked(spark):
    stock = job.load_contract("stock_changed")
    value = json.dumps(
        {
            "event_id": "s1",
            "event_type": "stock_reserved",
            "occurred_at": "2026-12-01T09:00:00Z",
            "producer": "t",
            "payload": {"product_id": 1, "warehouse_id": 1, "delta": -1, "quantity_after": -3},
        }
    )
    _, quarantine = job.stage_events(raw_events(spark, [value], "inventory"), stock, "inventory")
    assert "quantity_after_below_0" in quarantine.collect()[0].reasons
    click = job.load_contract("click")
    value = json.dumps(
        {
            "event_id": "c1",
            "event_type": "page_view",
            "occurred_at": "2026-12-01T09:00:00Z",
            "producer": "t",
            "payload": {"session_id": "s", "page": "/", "device": "fridge"},
        }
    )
    _, quarantine = job.stage_events(raw_events(spark, [value], "clicks"), click, "clicks")
    assert "bad_device" in quarantine.collect()[0].reasons


CUSTOMER_COLUMNS = (
    "id int, name string, email string, _batch_id string, _extracted_at timestamp, _source string, ingest_date date"
)


def customers(spark, rows):
    return spark.createDataFrame(rows, CUSTOMER_COLUMNS)


def test_only_the_last_snapshot_of_the_day_is_kept(spark):
    day = date(2026, 12, 1)
    raw = customers(
        spark,
        [
            (1, "Old", "old@example.com", "b1", datetime(2026, 12, 1, 8), "s", day),
            (1, "Client 1", "client1@example.com", "b2", datetime(2026, 12, 1, 18), "s", day),
        ],
    )
    staged, _ = job.stage_table(raw, "orders", "customers", salt="pepper")
    assert [r._batch_id for r in staged.collect()] == ["b2"]


def test_email_is_hashed_with_the_salt_and_never_staged(spark):
    import hashlib

    day = date(2026, 12, 1)
    raw = customers(spark, [(36, "Client 36", " Client36@Example.com ", "b", T0, "s", day)])
    staged, _ = job.stage_table(raw, "orders", "customers", salt="pepper")
    row = staged.collect()[0]
    assert "email" not in staged.columns and "name" not in staged.columns
    assert row.email_hash == hashlib.sha256(b"pepperclient36@example.com").hexdigest()
    other, _ = job.stage_table(raw, "orders", "customers", salt="other-salt")
    assert other.collect()[0].email_hash != row.email_hash


def test_refuses_to_stage_customers_without_a_salt(spark):
    raw = customers(spark, [(1, "a", "a@example.com", "b", T0, "s", date(2026, 12, 1))])
    with pytest.raises(SystemExit):
        job.stage_table(raw, "orders", "customers", salt=None)


def test_bad_rows_and_duplicate_keys_go_to_quarantine(spark):
    cols = "product_id int, warehouse_id int, quantity int, _batch_id string, _extracted_at timestamp, ingest_date date"
    day = date(2026, 12, 1)
    raw = spark.createDataFrame(
        [(1, 1, 10, "b", T0, day), (2, 1, -1, "b", T0, day), (3, 1, 5, "b", T0, day), (3, 1, 6, "b", T0, day)], cols
    )
    staged, quarantine = job.stage_table(raw, "inventory", "stock")
    assert [r.product_id for r in staged.collect()] == [1]
    reasons = {r.product_id: r.reasons for r in quarantine.collect()}
    assert reasons[2] == ["negative_quantity"]
    assert reasons[3] == ["duplicate_key"]
    assert "snapshot_date" in staged.columns


def test_since_defaults_to_the_last_two_days():
    assert job.since_date([], date(2026, 12, 1)) == date(2026, 11, 30)
    assert job.since_date(["--since", "2026-11-01"], date(2026, 12, 1)) == date(2026, 11, 1)
