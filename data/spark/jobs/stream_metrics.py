"""Kafka offsets processed by a streaming job, served to Prometheus, so that the lag of Spark can be measured.

Spark keeps the offsets it has read in its checkpoint and never commits them to Kafka, so kafka-exporter sees no
consumer group to measure. After every micro-batch this listener records, per query, topic and partition, the next
offset the query will read (`endOffset`), and serves it on http://<job>:9108/metrics:

    spark_kafka_processed_offset{query="kafka_to_raw",topic="clicks",partition="0"} 12345

Prometheus subtracts it from the end of the partition (kafka_topic_partition_current_offset, kafka-exporter): that is
the number of messages Kafka holds that the query has not read yet (query_topic:spark_kafka_lag:sum, kpis.yml).

Usage, in main() before starting the queries: stream_metrics.install(spark)
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 9108


def processed_offsets(sources) -> dict[tuple[str, int], int]:
    """(topic, partition) -> next offset to read, from the `sources` of a query progress (Kafka sources only).

    Each source is a dict or a pyspark SourceProgress; its endOffset is a JSON object {"topic": {"0": 12, ...}},
    as a string or already parsed. Other sources (rate, files) are skipped.
    """
    offsets: dict[tuple[str, int], int] = {}
    for source in sources or []:
        get = source.get if isinstance(source, dict) else lambda key, s=source: getattr(s, key, None)
        if not str(get("description") or "").startswith("Kafka"):
            continue
        end = get("endOffset")
        if isinstance(end, str):
            try:
                end = json.loads(end)
            except ValueError:
                continue
        for topic, partitions in (end or {}).items():
            for partition, offset in partitions.items():
                if int(offset) >= 0:  # -1 / -2: latest / earliest, not a real position
                    offsets[(topic, int(partition))] = int(offset)
    return offsets


class OffsetStore:
    """Last processed offsets of every query of this job, shared by the listener and the HTTP thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._offsets: dict[tuple[str, str, int], int] = {}

    def update(self, query: str, offsets: dict[tuple[str, int], int]) -> None:
        with self._lock:
            for (topic, partition), offset in offsets.items():
                self._offsets[(query, topic, partition)] = offset

    def render(self) -> str:
        """Prometheus text format."""
        lines = [
            "# HELP spark_kafka_processed_offset Next Kafka offset the streaming query will read (its checkpoint).",
            "# TYPE spark_kafka_processed_offset gauge",
        ]
        with self._lock:
            items = sorted(self._offsets.items())
        for (query, topic, partition), offset in items:
            labels = f'query="{query}",topic="{topic}",partition="{partition}"'
            lines.append(f"spark_kafka_processed_offset{{{labels}}} {offset}")
        return "\n".join(lines) + "\n"


def make_listener(store: OffsetStore):
    """A StreamingQueryListener recording the offsets of every progress (pyspark imported here, not at the top)."""
    from pyspark.sql.streaming import StreamingQueryListener

    class OffsetsListener(StreamingQueryListener):
        def onQueryStarted(self, event) -> None:
            pass

        def onQueryProgress(self, event) -> None:
            progress = event.progress
            store.update(progress.name or str(progress.id), processed_offsets(progress.sources))

        def onQueryIdle(self, event) -> None:
            pass

        def onQueryTerminated(self, event) -> None:
            pass

    return OffsetsListener()


def serve(store: OffsetStore, port: int = PORT) -> ThreadingHTTPServer:
    """Serve GET /metrics in a daemon thread; returns the server (port 0 = any free port, for the tests)."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/metrics":
                self.send_error(404)
                return
            body = store.render().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:  # one line per scrape every 5 s would drown the job's own logs
            pass

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, name="stream-metrics", daemon=True).start()
    return server


def install(spark, port: int = PORT) -> OffsetStore:
    store = OffsetStore()
    spark.streams.addListener(make_listener(store))
    serve(store, port)
    print(f"stream metrics: Kafka offsets on :{port}/metrics", flush=True)
    return store
