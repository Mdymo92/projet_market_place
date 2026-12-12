"""Print the transfer indicators of the lake (docs/performance.md), from what the jobs measured themselves.

- batch: rows, seconds and rows per second of each extraction (raw/postgres/_runs, raw/mongo/_runs) and of each
  staging dataset (staging/_runs), last run and median over the last 10 runs
- real time: event to Kafka latency (consumption/realtime_kpis) and event to alert latency per type
  (consumption/alerts), over the last 24 hours
- freshness: how old the newest row of each consumption table is

Runs in the dashboard-api container, which has deltalake and the MinIO keys:
  docker compose exec -T dashboard-api python - < data/lake/tools/lake_perf.py
PowerShell:
  Get-Content data/lake/tools/lake_perf.py | docker compose exec -T dashboard-api python -
"""

import statistics
from datetime import UTC, datetime, timedelta

from deltalake import DeltaTable

from app.core.config import get_settings

s = get_settings()
OPTIONS = {
    "AWS_ENDPOINT_URL": s.s3_endpoint,
    "AWS_ACCESS_KEY_ID": s.s3_access_key,
    "AWS_SECRET_ACCESS_KEY": s.s3_secret_key,
    "AWS_REGION": "us-east-1",
    "AWS_ALLOW_HTTP": "true",
}
LAST_RUNS = 10


def rows(path: str) -> list[dict]:
    try:
        return DeltaTable(f"s3://{path}", storage_options=OPTIONS).to_pyarrow_table().to_pylist()
    except Exception:  # not written yet
        return []


def rate(n: int, seconds: float | None) -> str:
    return f"{n / seconds:8.0f}" if seconds else "       -"


def runs_table(title: str, runs: list[dict], at_key: str, name, count_key: str) -> None:
    print(f"\n{title}")
    print(f"  {'dataset':<32} {'rows':>7} {'seconds':>8} {'rows/s':>8}   median rows/s over the last {LAST_RUNS} runs")
    by_name: dict[str, list[dict]] = {}
    for r in runs:
        by_name.setdefault(name(r), []).append(r)
    for dataset, rs in sorted(by_name.items()):
        rs = sorted(rs, key=lambda r: r[at_key])
        last = rs[-1]
        rates = [r[count_key] / r["seconds"] for r in rs[-LAST_RUNS:] if r.get("seconds")]
        median = f"{statistics.median(rates):8.0f} ({len(rates)} runs)" if rates else "       -"
        seconds = last.get("seconds")
        print(f"  {dataset:<32} {last[count_key]:>7} {seconds or 0:>8.1f} {rate(last[count_key], seconds)}   {median}")


runs_table(
    "Extraction PostgreSQL -> raw (raw/postgres/_runs)",
    rows("raw/postgres/_runs"),
    "extracted_at",
    lambda r: f"{r['schema']}.{r['table']}",
    "rows",
)
runs_table(
    "Extraction MongoDB -> raw (raw/mongo/_runs)",
    rows("raw/mongo/_runs"),
    "extracted_at",
    lambda r: f"{r['database']}.{r['collection']}",
    "rows",
)
runs_table("raw -> staging (staging/_runs)", rows("staging/_runs"), "run_at", lambda r: r["dataset"], "rows_read")

now = datetime.now(UTC).replace(tzinfo=None)  # the lake stores UTC timestamps without zone
since = now - timedelta(hours=24)
print("\nReal time, last 24 hours")
minutes = [m for m in rows("consumption/realtime_kpis") if m["window_start"] >= since]
if minutes:
    avg = statistics.mean(m["avg_ingest_latency_ms"] for m in minutes if m["avg_ingest_latency_ms"] is not None)
    worst = max(m["max_ingest_latency_ms"] for m in minutes if m["max_ingest_latency_ms"] is not None)
    print(f"  event to Kafka: average {avg:.0f} ms, max {worst:.0f} ms over {len(minutes)} minutes")
    print(f"  events per minute: median {statistics.median(m['events'] for m in minutes):.0f}")
else:
    print("  no KPI minute in the last 24 hours (is spark-alerts running?)")
by_type: dict[str, list[float]] = {}
for a in rows("consumption/alerts"):
    if a["at"] >= since and a.get("latency_ms") is not None:
        by_type.setdefault(a["type"], []).append(a["latency_ms"] / 1000)
for t, v in sorted(by_type.items()):
    print(f"  event to alert {t:<22} median {statistics.median(v):7.1f} s, max {max(v):7.1f} s over {len(v)} alerts")

print("\nFreshness of the consumption tables (newest computed_at, or newest day)")
for table in [
    "kpis_daily",
    "orders_hourly",
    "warehouse_fill_daily",
    "top_products_daily",
    "sales_by_category_daily",
    "product_similarity",
]:
    rs = rows(f"consumption/{table}")
    if not rs:
        print(f"  {table:<26} missing")
        continue
    if "computed_at" in rs[0]:
        age = now - max(r["computed_at"] for r in rs)
        print(f"  {table:<26} computed {age.total_seconds() / 60:.0f} min ago, {len(rs)} rows")
    else:
        print(f"  {table:<26} newest day {max(r['day'] for r in rs)}, {len(rs)} rows")
