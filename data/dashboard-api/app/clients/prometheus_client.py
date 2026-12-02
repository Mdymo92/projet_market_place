"""Health of the services from Prometheus (tab Observabilite): up, request rate, error rate, p95 latency."""

from app.clients.resilience import ResilientClient
from app.core.config import get_settings

QUERIES = {
    "up": 'up{job="services"}',
    "rps": 'sum by (instance) (rate(http_requests_total{job="services"}[1m]))',
    "errors": 'sum by (instance) (rate(http_requests_total{job="services",status=~"5.."}[1m]))',
    "p95": "histogram_quantile(0.95, sum by (le, instance) "
    '(rate(http_request_duration_seconds_bucket{job="services"}[1m])))',
}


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
            value = float(r["value"][1])
            if value == value:  # not NaN
                out[r["metric"]["instance"]] = value
        return out
