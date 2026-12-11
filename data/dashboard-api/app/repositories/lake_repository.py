"""Reads the Delta tables of the lake consumption zone (owner: Ilyes), without Spark (deltalake / delta-rs).

The tables are written by data/spark/jobs/curated_to_consumption.py (`make lake`), partitioned by `day`.
A table that does not exist yet (lake never run) reads as empty: the dashboard shows zeros, not an error.
Each table is opened at most every `cache_s` seconds: the lake is a batch, a fresher read would change nothing.
The two tables the streaming job writes (alerts, realtime_kpis) are re-read every 5 s.

A table is read by one request at a time (a lock per table): a page opens with ~10 calls at once, and each reading
the whole table on its own made the service go over its memory limit (256 MB) and get killed. The alerts table
grows all day (one abandoned cart alert per session) and stays in Arrow, its compact columnar form: only the
alerts asked for become Python objects.
"""

import json
import threading
import time
from collections import defaultdict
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
        self._cache: dict[str, tuple[float, object]] = {}
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    def _arrow(self, table: str):
        """The whole table as a pyarrow Table (empty when the table does not exist yet), cached."""
        cached = self._cache.get(table)
        ttl = min(self.cache_s, 5.0) if table in self.STREAMED else self.cache_s
        if cached and time.monotonic() - cached[0] < ttl:
            return cached[1]
        with self._locks[table]:  # the other requests wait for this read instead of each doing their own
            cached = self._cache.get(table)
            if cached and time.monotonic() - cached[0] < ttl:
                return cached[1]
            import pyarrow as pa
            from deltalake import DeltaTable
            from deltalake.exceptions import TableNotFoundError

            try:
                data = DeltaTable(f"{self.root}/{table}", storage_options=self.storage_options).to_pyarrow_table()
            except TableNotFoundError:
                data = pa.table({})
            self._cache[table] = (time.monotonic(), data)
            return data

    def file_stats(self, table: str) -> tuple[int, int] | None:
        """(number of data files, total bytes) of the table's current version, None if it does not exist yet.

        Reads the Delta log only (no data). Cached 60 s: small files pile up over hours, not seconds.
        """
        key = f"files:{table}"
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < 60:
            return cached[1]
        with self._locks[key]:
            from deltalake import DeltaTable
            from deltalake.exceptions import TableNotFoundError

            try:
                adds = DeltaTable(f"{self.root}/{table}", storage_options=self.storage_options).get_add_actions()
                stats = (adds.num_rows, int(sum(adds.column("size_bytes").to_pylist())))
            except TableNotFoundError:
                stats = None
            self._cache[key] = (time.monotonic(), stats)
            return stats

    def _rows(self, table: str) -> list[dict]:
        return self._arrow(table).to_pylist()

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

    def similar_products(self, product_id: int) -> list[dict]:
        """The "souris similaires" of one product (consumption/product_similarity, rebuilt each batch), best first."""
        import pyarrow.compute as pc

        data = self._arrow("product_similarity")
        if data.num_rows == 0:
            return []
        rows = data.filter(pc.equal(data["product_id"], product_id)).to_pylist()
        return sorted(rows, key=lambda r: r["rank"])

    def warehouse_fill(self, day: date) -> list[dict]:
        return [r for r in self._rows("warehouse_fill_daily") if r["day"] == day]

    def alerts(self, limit: int, alert_type: str | None = None) -> list[dict]:
        import pyarrow.compute as pc

        data = self._arrow("alerts")
        if data.num_rows == 0:
            return []
        import pyarrow as pa

        # pick the newest rows on the 3 small columns only, then copy just those rows: no copy of the whole table
        keys = pa.table({"row": pa.array(range(data.num_rows)), "at": data["at"], "alert_id": data["alert_id"]})
        if alert_type is not None:
            keys = keys.filter(pc.equal(data["type"], alert_type))
        if keys.num_rows == 0:
            return []
        newest = pc.select_k_unstable(
            keys, k=min(limit, keys.num_rows), sort_keys=[("at", "descending"), ("alert_id", "descending")]
        )
        rows = data.take(pc.take(keys["row"], newest)).to_pylist()
        rows.sort(key=lambda r: (r["at"], r["alert_id"]), reverse=True)  # select_k gives the k newest, unordered
        return [r | {"context": json.loads(r["context"]) if r.get("context") else None} for r in rows]

    def realtime(self, since: datetime) -> list[dict]:
        rows = [r for r in self._rows("realtime_kpis") if r["window_start"] >= since]
        return sorted(rows, key=lambda r: r["window_start"])

    def realtime_since_minutes(self, now: datetime, minutes: int) -> list[dict]:
        return self.realtime(now - timedelta(minutes=minutes))
