"""Reads the Delta tables of the lake consumption zone (owner: Ilyes), without Spark (deltalake / delta-rs).

The tables are written by data/spark/jobs/curated_to_consumption.py (`make lake`), partitioned by `day`.
A table that does not exist yet (lake never run) reads as empty: the dashboard shows zeros, not an error.
Each table is opened at most every `cache_s` seconds: the lake is a batch, a fresher read would change nothing.
The two tables the streaming job writes (alerts, realtime_kpis) are re-read every 5 s.
"""

import json
import time
from datetime import date, datetime, timedelta

from app.core.config import get_settings


class LakeRepository:
    STREAMED = {"alerts", "realtime_kpis"}

    def __init__(self, root: str | None = None, storage_options: dict | None = None, cache_s: float = 30.0):
        s = get_settings()
        self.root = (root or s.lake_consumption_uri).rstrip("/")
        self.storage_options = (
            storage_options
            if storage_options is not None
            else {
                "AWS_ENDPOINT_URL": s.s3_endpoint,
                "AWS_ACCESS_KEY_ID": s.s3_access_key,
                "AWS_SECRET_ACCESS_KEY": s.s3_secret_key,
                "AWS_REGION": "us-east-1",
                "AWS_ALLOW_HTTP": "true",  # MinIO inside the Docker network
            }
        )
        self.cache_s = cache_s
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    def _rows(self, table: str) -> list[dict]:
        cached = self._cache.get(table)
        ttl = min(self.cache_s, 5.0) if table in self.STREAMED else self.cache_s
        if cached and time.monotonic() - cached[0] < ttl:
            return cached[1]
        from deltalake import DeltaTable
        from deltalake.exceptions import TableNotFoundError

        try:
            rows = (
                DeltaTable(f"{self.root}/{table}", storage_options=self.storage_options).to_pyarrow_table().to_pylist()
            )
        except TableNotFoundError:
            rows = []
        self._cache[table] = (time.monotonic(), rows)
        return rows

    def kpis(self, day: date) -> dict | None:
        return next((r for r in self._rows("kpis_daily") if r["day"] == day), None)

    def kpis_history(self, last_day: date, days: int) -> list[dict]:
        rows = [r for r in self._rows("kpis_daily") if 0 <= (last_day - r["day"]).days < days]
        return sorted(rows, key=lambda r: r["day"])

    def orders_hourly(self, day: date) -> list[dict]:
        return sorted((r for r in self._rows("orders_hourly") if r["day"] == day), key=lambda r: r["hour"])

    def top_products(self, day: date, limit: int) -> list[dict]:
        rows = [r for r in self._rows("top_products_daily") if r["day"] == day and r["rank"] <= limit]
        return sorted(rows, key=lambda r: r["rank"])

    def warehouse_fill(self, day: date) -> list[dict]:
        return [r for r in self._rows("warehouse_fill_daily") if r["day"] == day]

    def alerts(self, limit: int, alert_type: str | None = None) -> list[dict]:
        rows = [r for r in self._rows("alerts") if alert_type is None or r["type"] == alert_type]
        rows = sorted(rows, key=lambda r: (r["at"], r["alert_id"]), reverse=True)[:limit]
        return [r | {"context": json.loads(r["context"]) if r.get("context") else None} for r in rows]

    def realtime(self, since: datetime) -> list[dict]:
        rows = [r for r in self._rows("realtime_kpis") if r["window_start"] >= since]
        return sorted(rows, key=lambda r: r["window_start"])

    def realtime_since_minutes(self, now: datetime, minutes: int) -> list[dict]:
        return self.realtime(now - timedelta(minutes=minutes))
