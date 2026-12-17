"""Lit les tables Delta de la zone consumption du lake (responsable : Ilyes), sans Spark (deltalake / delta-rs).

Les tables sont écrites par data/spark/jobs/curated_to_consumption.py (`make lake`), partitionnées par `day`.
Une table qui n'existe pas encore (lake jamais lancé) se lit vide : le dashboard montre des zéros, pas une erreur.
Chaque table est ouverte au plus toutes les `cache_s` secondes : le lake est un batch, une lecture plus fraîche ne
changerait rien.
Les deux tables écrites par le job de streaming (alerts, realtime_kpis) sont relues toutes les 5 s.

Une table est lue par une seule requête à la fois (un verrou par table) : une page s'ouvre avec ~10 appels en même
temps, et chacun
lisant toute la table de son côté faisait dépasser au service sa limite mémoire (256 Mo) et il était tué. La table
des alertes
grossit toute la journée (une alerte de panier abandonné par session) et reste en Arrow, sa forme en colonnes
compacte : seules les
alertes demandées deviennent des objets Python.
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
                "AWS_ALLOW_HTTP": "true",  # MinIO dans le réseau Docker
            }
        )
        self.cache_s = cache_s
        self._cache: dict[str, tuple[float, object]] = {}
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    def _arrow(self, table: str):
        """Toute la table en Table pyarrow (vide quand la table n'existe pas encore), en cache."""
        cached = self._cache.get(table)
        ttl = min(self.cache_s, 5.0) if table in self.STREAMED else self.cache_s
        if cached and time.monotonic() - cached[0] < ttl:
            return cached[1]
        with self._locks[table]:  # les autres requêtes attendent cette lecture au lieu de faire chacune la leur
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
        """(nombre de fichiers de données, octets au total) de la version courante de la table, None si elle n'existe
        pas encore.

        Lit seulement le log Delta (pas les données). En cache 60 s : les petits fichiers s'accumulent en heures,
        pas en secondes.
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
        """Les "souris similaires" d'un produit (consumption/product_similarity, reconstruite à chaque batch), les
        meilleures d'abord."""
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

        # choisir les lignes les plus récentes sur les 3 petites colonnes seulement, puis copier juste ces lignes :
        # pas de copie de toute la table
        keys = pa.table({"row": pa.array(range(data.num_rows)), "at": data["at"], "alert_id": data["alert_id"]})
        if alert_type is not None:
            keys = keys.filter(pc.equal(data["type"], alert_type))
        if keys.num_rows == 0:
            return []
        newest = pc.select_k_unstable(
            keys, k=min(limit, keys.num_rows), sort_keys=[("at", "descending"), ("alert_id", "descending")]
        )
        rows = data.take(pc.take(keys["row"], newest)).to_pylist()
        # select_k donne les k plus récentes, sans ordre
        rows.sort(key=lambda r: (r["at"], r["alert_id"]), reverse=True)
        return [r | {"context": json.loads(r["context"]) if r.get("context") else None} for r in rows]

    def realtime(self, since: datetime) -> list[dict]:
        rows = [r for r in self._rows("realtime_kpis") if r["window_start"] >= since]
        return sorted(rows, key=lambda r: r["window_start"])

    def realtime_since_minutes(self, now: datetime, minutes: int) -> list[dict]:
        return self.realtime(now - timedelta(minutes=minutes))
