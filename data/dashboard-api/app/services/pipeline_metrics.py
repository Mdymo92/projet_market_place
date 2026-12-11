"""Latency and freshness of the streaming pipeline, as Prometheus gauges on the /metrics of the dashboard API.

The streaming job (spark-alerts) writes its measures into the lake, not into Prometheus: event time to Kafka per
minute (consumption/realtime_kpis) and event time to alert (consumption/alerts). This collector reads them back
at each scrape (every 5 s; the lake repository re-reads those two tables at most every 5 s), so Grafana and
tab 5 follow them live next to the API and Kafka KPIs (indicators I3, I4 and I6 of docs/performance.md).

It also gives the number and average size of the data files of the tables the streaming job writes: each
micro-batch adds files, and thousands of small files slow every read (analyst indicator of the brief).
"""

import logging
import statistics
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone

from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from app.repositories.lake_repository import LakeRepository

log = logging.getLogger(__name__)

FILE_TABLES = ("alerts", "realtime_kpis", "kpis_daily")  # the 2 written every 10 s by streaming, 1 batch to compare
ALERTS_PER_TYPE = 20  # the alert latency is the median of the last 20 alerts of each type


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
            minutes = self.lake.realtime(now - timedelta(days=1))  # no events for a while: the age grows
            alerts = self.lake.alerts(500)
        except Exception as exc:  # the lake is unreadable (MinIO down): no gauge rather than a failed scrape
            log.warning("pipeline metrics unavailable: %s", exc)
            return  # and no file stats either: each would wait for MinIO in turn
        if minutes:
            last = minutes[-1]
            for stat in ("avg", "max"):
                if last.get(f"{stat}_ingest_latency_ms") is not None:
                    ingest.add_metric([stat], max(0.0, float(last[f"{stat}_ingest_latency_ms"])))
            events.add_metric([], float(last.get("events") or 0))
            age.add_metric([], (now - last["window_start"]).total_seconds())
        by_type: dict[str, list[float]] = {}
        for a in alerts:  # newest first
            if a.get("latency_ms") is not None and len(by_type.setdefault(a["type"], [])) < ALERTS_PER_TYPE:
                by_type[a["type"]].append(a["latency_ms"] / 1000)
        for alert_type, latencies in sorted(by_type.items()):
            if latencies:
                alert.add_metric([alert_type], statistics.median(latencies))
        yield from (ingest, events, age, alert)
        for table in FILE_TABLES:
            try:
                stats = self.lake.file_stats(table)
            except Exception as exc:  # leave the table out of this scrape
                log.warning("lake file stats of %s unavailable: %s", table, exc)
                continue
            if stats and stats[0]:
                files.add_metric([table], float(stats[0]))
                file_size.add_metric([table], stats[1] / stats[0])
        yield from (files, file_size)
