"""API HTTP de Prometheus (onglet Observabilité) : santé des services et KPI de performance.

Les requêtes lisent les règles d'enregistrement de observability/prometheus/kpis.yml, donc l'API, Grafana et les alertes
montrent les mêmes chiffres à partir d'une seule définition.
"""

from datetime import datetime

from app.clients.resilience import ResilientClient
from app.core.config import get_settings

QUERIES = {
    "up": 'up{job="services"}',
    "rps": "instance:http_requests:rate1m",
    "error_ratio": "instance:http_errors:ratio_rate1m",
    "p95_ms": "instance:http_latency_ms:p95_1m",
}


def _number(raw: str) -> float | None:
    value = float(raw)
    return value if value == value and value not in (float("inf"), float("-inf")) else None  # NaN : pas de trafic


class PrometheusClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("prometheus", s.prometheus_url, timeout_s=s.http_timeout_s)

    async def instant(self, name: str) -> dict[str, float]:
        """{instance: valeur} d'une requête (NaN, par exemple un p95 sans trafic, est laissé de côté)."""
        resp = await self._http.get("/api/v1/query", params={"query": QUERIES[name]})
        resp.raise_for_status()
        out = {}
        for r in resp.json()["data"]["result"]:
            value = _number(r["value"][1])
            if value is not None:
                out[r["metric"]["instance"]] = value
        return out

    async def range(self, expr: str, start: datetime, end: datetime, step_s: int) -> dict[int, float]:
        """{seconde unix: valeur} d'une requête qui renvoie une série (la première s'il y en a plusieurs) ; pas de
        point = pas de donnée."""
        params = {"query": expr, "start": start.timestamp(), "end": end.timestamp(), "step": step_s}
        resp = await self._http.get("/api/v1/query_range", params=params)
        resp.raise_for_status()
        result = resp.json()["data"]["result"]
        if not result:
            return {}
        out = {}
        for ts, raw in result[0]["values"]:
            value = _number(raw)
            if value is not None:
                out[int(round(float(ts)))] = value
        return out
