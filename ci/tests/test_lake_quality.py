"""Rapport qualité du lake (data/lake/tools/lake_quality.py) : objectifs, raisons et chiffres sur des lancements faits
à la main."""

import importlib.util
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from conftest import ROOT


def load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # deltalake et pyspark ne sont importés que dans main()
    return module


Q = load("data/lake/tools/lake_quality.py", "lake_quality")
NOW = datetime(2026, 12, 5, 12, 0)
PARIS = ZoneInfo("Europe/Paris")
PII_OK = {"staging/postgres/orders/customers": ["id", "email_hash"], "quarantine/postgres/orders/customers": None}


def run(run_id="r2", at=NOW - timedelta(hours=1), **overrides):
    """Un lancement de raw_to_staging : chaque jeu de données, 100 lignes lues et valides, sauf indication contraire."""
    rows = []
    for d in Q.DATASETS:
        r = dict(run_id=run_id, run_at=at, dataset=d, rows_read=100, rows_valid=100, rows_quarantined=0,
                 duplicates_dropped=0, rows_written=100, seconds=1.0)  # fmt: skip
        r.update(overrides.get(d, {}))
        rows.append(r)
    return rows


def goals(runs, pii=PII_OK):
    return {n: ok for n, _, ok, _ in Q.objectives(Q.latest_run(runs), NOW, pii)}


def test_datasets_are_the_ones_the_staging_job_writes():
    job = load("data/spark/jobs/raw_to_staging.py", "raw_to_staging")
    expected = [f"events/{t}" for t in job.TOPIC_CONTRACTS] + [f"postgres/{s}/{t}" for s, t in job.TABLE_RULES]
    assert Q.DATASETS == [*expected, "mongo/catalog"]


def test_a_clean_run_meets_every_objective():
    report, ok = Q.render(run(), {}, PII_OK, NOW, PARIS)
    assert ok
    assert "**Objectifs atteints : 5/5**" in report
    assert "Aucune ligne en quarantaine." in report


def test_only_the_newest_run_is_judged():
    old = run("r1", NOW - timedelta(days=3), **{"events/clicks": {"rows_valid": 1}})  # lignes perdues, mais anciennes
    assert all(goals(old + run()).values())
    assert not goals(old)["Q1"]


def test_a_lost_row_misses_q1():
    lost = run(**{"events/orders": {"rows_valid": 97, "rows_quarantined": 1, "duplicates_dropped": 1}})
    assert not goals(lost)["Q1"]
    dupes = run(**{"events/orders": {"rows_valid": 97, "rows_quarantined": 1, "duplicates_dropped": 2}})
    assert goals(dupes)["Q1"]


def test_a_missing_source_misses_q2():
    assert not goals([r for r in run() if r["dataset"] != "mongo/catalog"])["Q2"]


def test_rejection_rate_above_5_percent_misses_q3():
    assert goals(run(**{"events/shipments": {"rows_valid": 95, "rows_quarantined": 5}}))["Q3"]
    assert not goals(run(**{"events/shipments": {"rows_valid": 94, "rows_quarantined": 6}}))["Q3"]


def test_an_old_run_misses_q4():
    assert not goals(run(at=NOW - timedelta(hours=25)))["Q4"]


def test_an_email_in_staging_or_quarantine_misses_q5():
    assert not goals(run(), {"staging/postgres/orders/customers": ["id", "email", "email_hash"]})["Q5"]
    assert not goals(run(), {**PII_OK, "quarantine/postgres/orders/customers": ["id", "name", "email_hash"]})["Q5"]
    assert not goals(run(), {"staging/postgres/orders/customers": ["id"]})["Q5"]  # hash manquant
    assert not goals(run(), {"staging/postgres/orders/customers": None})["Q5"]  # rien de vérifié


def test_run_times_read_with_their_utc_zone():
    aware = [{**r, "run_at": r["run_at"].replace(tzinfo=ZoneInfo("UTC"))} for r in run()]
    report, ok = Q.render(aware, {}, PII_OK, NOW, PARIS)
    assert ok
    assert "Dernier passage en staging : 05/12/2026 12:00" in report


def test_no_run_meets_nothing():
    _, ok = Q.render([], {}, PII_OK, NOW, PARIS)
    assert not ok


def test_reasons_count_every_failed_check_with_an_example():
    rows = [
        {"value": '{"event_type": "shipment_lost"}', "reasons": ["unknown_event_type", "units_below_1"]},
        {"value": "{not json", "reasons": ["invalid_json", "unknown_event_type"]},
    ]
    assert Q.reasons_of("events/shipments", rows) == [
        ("unknown_event_type", 2, '{"event_type": "shipment_lost"}'),
        ("invalid_json", 1, "{not json"),
        ("units_below_1", 1, '{"event_type": "shipment_lost"}'),
    ]


def test_the_example_is_the_row_that_fails_the_fewest_checks():
    rows = [
        {"value": "{cut", "reasons": ["invalid_json", "missing_warehouse_id", "missing_units"]},
        {"value": '{"units": 2}', "reasons": ["missing_warehouse_id"]},
    ]
    found = {reason: ex for reason, _, ex in Q.reasons_of("events/shipments", rows)}
    assert found == {"missing_warehouse_id": '{"units": 2}', "invalid_json": "{cut", "missing_units": "{cut"}


def test_snapshot_reasons_only_count_the_newest_copy():
    rows = [
        {"id": 1, "total_cents": -5, "reasons": ["negative_total"], "snapshot_date": date(2026, 12, 4)},
        {"id": 1, "total_cents": -5, "reasons": ["negative_total"], "snapshot_date": date(2026, 12, 5)},
    ]
    assert Q.reasons_of("postgres/orders/orders", rows) == [("negative_total", 1, "id=1, total_cents=-5")]


def test_examples_are_short_and_do_not_break_the_table():
    assert Q.example({"value": "a|b\n" + "x" * 200}).startswith("a\\|b x")
    assert len(Q.example({"value": "x" * 200})) == Q.EXAMPLE_CHARS


def test_report_shows_figures_in_paris_time():
    rows = [{"value": "{not json", "reasons": ["invalid_json"]}]
    runs = run(**{"events/shipments": {"rows_valid": 96, "rows_quarantined": 3, "duplicates_dropped": 1}})
    report, ok = Q.render(runs, {"events/shipments": rows}, PII_OK, NOW, PARIS)
    assert ok
    assert "| `events/shipments` | 100 | 96 | 100 | 3 | 1 | 3,00 % | oui |" in report
    assert "| `events/shipments` | `invalid_json` | 1 | `{not json` |" in report
    assert "Dernier passage en staging : 05/12/2026 12:00" in report  # 11:00 UTC
