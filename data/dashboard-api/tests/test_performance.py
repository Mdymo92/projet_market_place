"""Onglet 5 : KPI de performance depuis Prometheus (GET /v1/dashboard/performance) et les jauges du pipeline sur
/metrics."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import httpx
import yaml

from app.services.dashboard_service import PERFORMANCE_KPIS, DashboardService

UTC = timezone.utc  # noqa: UP017
NOW = datetime(2026, 12, 2, 11, 0, 7, tzinfo=UTC)
RULES = Path(__file__).resolve().parents[3] / "observability" / "prometheus" / "kpis.yml"


class FakeProm:
    """Chaque KPI répond une valeur fixe à chaque point, sauf les trous et les valeurs imposées données."""

    def __init__(self, last: dict[str, float | None] | None = None, down: bool = False):
        self.last, self.down, self.calls = last or {}, down, []

    async def range(self, expr, start, end, step_s):
        if self.down:
            raise httpx.ConnectError("prometheus is down")
        self.calls.append((expr, start, end, step_s))
        points = {
            int(start.timestamp()) + i * step_s: 1.0 for i in range(int((end - start).total_seconds()) // step_s + 1)
        }
        points.pop(int(start.timestamp()), None)  # premier point manquant : pas encore de donnée
        if expr in self.last:
            if self.last[expr] is None:
                points.pop(int(end.timestamp()), None)
            else:
                points[int(end.timestamp())] = self.last[expr]
        return points


def test_performance_grid_values_and_objectives():
    prom = FakeProm(
        last={
            "market:orders_latency_ms:p95_1m": 1250.0,  # au-dessus de 1000 ms
            "market:reads_latency_ms:p95_1m": 42.123,  # dans les 500 ms
            "market:kafka_lag_seconds:max": None,  # pas de donnée maintenant
            "market:http_errors:ratio_rate1m": None,  # aucune requête dans la minute
        }
    )
    perf = asyncio.run(DashboardService(None, prometheus=prom, now=NOW).performance(30))
    assert perf.step_s == 15 and len(perf.times) == 121  # 30 min toutes les 15 s, deux bornes comprises
    assert perf.times[-1] == NOW  # le dernier point est maintenant, pas la dernière borne de pas
    assert {c[3] for c in prom.calls} == {15} and len(prom.calls) == len(PERFORMANCE_KPIS)

    kpi = {i.id: i for i in perf.indicators}
    assert kpi["orders_p95_ms"].value == 1250.0 and kpi["orders_p95_ms"].ok is False
    assert kpi["reads_p95_ms"].value == 42.1 and kpi["reads_p95_ms"].ok is True
    assert kpi["kafka_lag"].value is None and kpi["kafka_lag"].ok is None  # pas de donnée : ni ok ni en échec
    assert kpi["gateway_rps"].objective is None and kpi["gateway_rps"].ok is None  # suivi, sans seuil
    assert kpi["gateway_rps"].values[0] is None and kpi["gateway_rps"].values[1] == 1.0  # trou gardé à null
    assert all(len(i.values) == len(perf.times) for i in perf.indicators)
    # aucune commande et aucun 5xx dans la minute : 0, pas "pas de donnée" (un p95 ou un ratio d'aucune requête vaut
    # NaN)
    assert kpi["error_ratio"].value == 0.0 and kpi["error_ratio"].ok is True
    assert None not in kpi["error_ratio"].values


def test_performance_step_grows_with_the_window():
    perf = asyncio.run(DashboardService(None, prometheus=FakeProm(), now=NOW).performance(360))
    assert perf.step_s == 180 and len(perf.times) == 121


def test_every_kpi_reads_a_recording_rule_of_kpis_yml():
    recorded = {r["record"] for g in yaml.safe_load(RULES.read_text())["groups"] for r in g["rules"] if "record" in r}
    assert {k.expr for k in PERFORMANCE_KPIS} <= recorded
    from app.clients.prometheus_client import QUERIES

    assert {q for name, q in QUERIES.items() if name != "up"} <= recorded


def test_performance_route_admin_only_and_503_when_prometheus_is_down(client, token):
    from app.main import app
    from app.routers.dashboard import get_dashboard_service

    app.dependency_overrides[get_dashboard_service] = lambda: DashboardService(None, prometheus=FakeProm(), now=NOW)
    try:
        assert client.get("/v1/dashboard/performance", headers=token("analyst")).status_code == 403
        r = client.get("/v1/dashboard/performance?minutes=60", headers=token("admin"))
        assert r.status_code == 200 and r.json()["step_s"] == 30
        assert client.get("/v1/dashboard/performance?minutes=2", headers=token("admin")).status_code == 422
        app.dependency_overrides[get_dashboard_service] = lambda: DashboardService(
            None, prometheus=FakeProm(down=True), now=NOW
        )
        assert client.get("/v1/dashboard/performance", headers=token("admin")).status_code == 503
    finally:
        app.dependency_overrides.pop(get_dashboard_service, None)


# ---------------------------------------------------------------- jauges du pipeline (lues dans le lake)


def samples(collector) -> dict[tuple, float]:
    return {(s.name, tuple(sorted(s.labels.items()))): s.value for m in collector.collect() for s in m.samples}


def test_pipeline_gauges_from_the_lake(lake_root):
    from app.repositories.lake_repository import LakeRepository
    from app.services.pipeline_metrics import PipelineCollector

    repo = LakeRepository(root=str(lake_root), storage_options={})
    got = samples(PipelineCollector(repo, now=lambda: datetime(2026, 12, 2, 11, 0, 30, tzinfo=UTC)))
    # dernière minute avec des événements : 10:59 (moy. 9 ms, max 30 ms, 3 événements), commencée il y a 90 s
    assert got[("market_pipeline_ingest_latency_ms", (("stat", "max"),))] == 30.0
    assert got[("market_pipeline_ingest_latency_ms", (("stat", "avg"),))] == 9.0
    assert got[("market_pipeline_events_per_minute", ())] == 3.0
    assert got[("market_pipeline_last_minute_age_seconds", ())] == 90.0
    assert got[("market_pipeline_alert_latency_seconds", (("alert_type", "abandoned_cart"),))] == 2.5
    assert got[("market_pipeline_alert_latency_seconds", (("alert_type", "order_spike"),))] == 0.8
    # fichiers de données des tables du lake, comptés depuis le log Delta (kpis_daily : un fichier par partition de
    # jour)
    assert got[("market_lake_files", (("table", "kpis_daily"),))] == 2.0
    assert got[("market_lake_files", (("table", "alerts"),))] == 1.0
    sizes = sorted(p.stat().st_size for p in (lake_root / "kpis_daily").rglob("*.parquet"))
    assert got[("market_lake_avg_file_bytes", (("table", "kpis_daily"),))] == sum(sizes) / 2


def test_lake_file_stats_follow_new_files_and_missing_tables(tmp_path):
    import pyarrow as pa
    from deltalake import write_deltalake

    from app.repositories.lake_repository import LakeRepository

    repo = LakeRepository(root=str(tmp_path), storage_options={})
    assert repo.file_stats("alerts") is None  # le job de streaming n'a jamais tourné
    for _ in range(3):  # trois micro-batchs : trois petits fichiers
        write_deltalake(str(tmp_path / "alerts"), pa.table({"x": [1, 2]}), mode="append")
    assert repo.file_stats("alerts") is None  # en cache 60 s : le scrape suivant les voit
    fresh = LakeRepository(root=str(tmp_path), storage_options={})
    files, size = fresh.file_stats("alerts")
    assert files == 3
    assert size == sum(p.stat().st_size for p in (tmp_path / "alerts").glob("*.parquet"))


def test_pipeline_gauges_median_of_the_last_alerts_and_unreadable_lake():
    from app.services.pipeline_metrics import ALERTS_PER_TYPE, PipelineCollector

    class FakeLake:
        def realtime(self, since):
            return []

        # les plus récentes d'abord : les 20 plus récentes sont rapides, les plus anciennes lentes
        def alerts(self, limit):
            fast = [{"type": "order_spike", "latency_ms": 40_000.0}] * ALERTS_PER_TYPE
            return (
                fast
                + [{"type": "order_spike", "latency_ms": 900_000.0}] * 30
                + [{"type": "low_stock", "latency_ms": None}]
            )

    got = samples(PipelineCollector(FakeLake(), now=lambda: NOW))
    assert got == {("market_pipeline_alert_latency_seconds", (("alert_type", "order_spike"),)): 40.0}

    class BrokenLake:
        def realtime(self, since):
            raise OSError("minio unreachable")

    assert samples(PipelineCollector(BrokenLake(), now=lambda: NOW)) == {}  # le scrape lui-même n'échoue pas


def test_latency_buckets_fine_enough_for_a_p95(client):
    client.get("/v1/dashboard/summary")  # 401, quand même mesuré
    body = client.get("/metrics").text
    assert 'http_request_duration_seconds_bucket{handler="/v1/dashboard/summary",le="0.025",method="GET"}' in body
