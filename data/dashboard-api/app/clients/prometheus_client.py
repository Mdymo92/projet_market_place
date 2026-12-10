"""Prometheus HTTP API (tab Observabilite): services health and the performance KPIs.

The queries read the recording rules of observability/prometheus/kpis.yml, so the API, Grafana and the alerts
show the same numbers from one definition.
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
    return value if value == value and value not in (float("inf"), float("-inf")) else None  # NaN: no traffic


class PrometheusClient:
    def __init__(self, http: ResilientClient | None = None):
        s = get_settings()
        self._http = http or ResilientClient("prometheus", s.prometheus_url, timeout_s=s.http_timeout_s)

    async def instant(self, name: str) -> dict[str, float]:
        """{instance: value} of one query (NaN, e.g. a p95 with no traffic, is left out)."""
        resp = await self._http.get("/api/v1/query", params={"query": QUERIES[name]})
        resp.raise_for_status()
        out = {}
        for r in resp.json()["data"]["result"]:
            value = _number(r["value"][1])
            if value is not None:
                out[r["metric"]["instance"]] = value
        return out

    async def range(self, expr: str, start: datetime, end: datetime, step_s: int) -> dict[int, float]:
        """{unix second: value} of a query returning one series (the first one if several); no point = no data."""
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
