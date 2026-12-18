"""Latence et fraîcheur du pipeline de streaming, en jauges Prometheus sur le /metrics de la dashboard API.

Le job de streaming (spark-alerts) écrit ses mesures dans le lake, pas dans Prometheus : de l'heure d'événement à
Kafka par
minute (consumption/realtime_kpis) et de l'heure d'événement à l'alerte (consumption/alerts). Ce collecteur les relit
à chaque scrape (toutes les 5 s ; le repository du lake relit ces deux tables au plus toutes les 5 s), pour que
Grafana et
l'onglet 5 les suivent en direct à côté des KPI de l'API et de Kafka (indicateurs I3, I4 et I6 de docs/performance.md).

Il donne aussi le nombre et la taille moyenne des fichiers de données des tables écrites par le job de streaming :
chaque
micro-batch ajoute des fichiers, et des milliers de petits fichiers ralentissent chaque lecture (indicateur analyst
du sujet).
"""

import logging
import statistics
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone

from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from app.repositories.lake_repository import LakeRepository

log = logging.getLogger(__name__)

# les 2 écrites toutes les 10 s par le streaming, 1 du batch pour comparer
FILE_TABLES = ("alerts", "realtime_kpis", "kpis_daily")
ALERTS_PER_TYPE = 20  # la latence d'alerte est la médiane des 20 dernières alertes de chaque type


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # noqa: UP017


class PipelineCollector(Collector):
    def __init__(self, lake: LakeRepository, now: Callable[[], datetime] = _utc_now):
        self.lake, self.now = lake, now

    def collect(self) -> Iterator[GaugeMetricFamily]:
        ingest = GaugeMetricFamily(
            "market_pipeline_ingest_latency_ms",
            "Event time to Kafka, last minute with events (stat=avg or max)",
            labels=["stat"],
        )
        events = GaugeMetricFamily("market_pipeline_events_per_minute", "Events counted in the last minute with events")
        age = GaugeMetricFamily(
            "market_pipeline_last_minute_age_seconds", "Seconds since the start of the last minute with events"
        )
        alert = GaugeMetricFamily(
            "market_pipeline_alert_latency_seconds",
            f"Event time to alert, median of the last {ALERTS_PER_TYPE} alerts of each type",
            labels=["alert_type"],
        )
        files = GaugeMetricFamily("market_lake_files", "Data files of the current version of a table", labels=["table"])
        file_size = GaugeMetricFamily(
            "market_lake_avg_file_bytes", "Average size of the data files of a lake table", labels=["table"]
        )
        now = self.now()
        try:
            minutes = self.lake.realtime(now - timedelta(days=1))  # pas d'événement depuis un moment : l'âge augmente
            alerts = self.lake.alerts(500)
        except Exception as exc:  # le lake est illisible (MinIO tombé) : pas de jauge plutôt qu'un scrape en échec
            log.warning("pipeline metrics unavailable: %s", exc)
            return  # et pas de statistiques de fichiers non plus : chacune attendrait MinIO à son tour
        if minutes:
            last = minutes[-1]
            for stat in ("avg", "max"):
                if last.get(f"{stat}_ingest_latency_ms") is not None:
                    ingest.add_metric([stat], max(0.0, float(last[f"{stat}_ingest_latency_ms"])))
            events.add_metric([], float(last.get("events") or 0))
            age.add_metric([], (now - last["window_start"]).total_seconds())
        by_type: dict[str, list[float]] = {}
        for a in alerts:  # les plus récentes d'abord
            if a.get("latency_ms") is not None and len(by_type.setdefault(a["type"], [])) < ALERTS_PER_TYPE:
                by_type[a["type"]].append(a["latency_ms"] / 1000)
        for alert_type, latencies in sorted(by_type.items()):
            if latencies:
                alert.add_metric([alert_type], statistics.median(latencies))
        yield from (ingest, events, age, alert)
        for table in FILE_TABLES:
            try:
                stats = self.lake.file_stats(table)
            except Exception as exc:  # laisser la table de côté pour ce scrape
                log.warning("lake file stats of %s unavailable: %s", table, exc)
                continue
            if stats and stats[0]:
                files.add_metric([table], float(stats[0]))
                file_size.add_metric([table], stats[1] / stats[0])
        yield from (files, file_size)
