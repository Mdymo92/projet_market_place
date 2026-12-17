"""Offsets Kafka traités par un job de streaming, exposés à Prometheus, pour pouvoir mesurer le lag de Spark.

Spark garde les offsets qu'il a lus dans son checkpoint et ne les committe jamais dans Kafka, donc kafka-exporter ne
voit aucun
consumer group à mesurer. Après chaque micro-batch, ce listener enregistre, par requête, topic et partition, le prochain
offset que la requête lira (`endOffset`), et l'expose sur http://<job>:9108/metrics :

    spark_kafka_processed_offset{query="kafka_to_raw",topic="clicks",partition="0"} 12345

Prometheus le soustrait de la fin de la partition (kafka_topic_partition_current_offset, kafka-exporter) : c'est
le nombre de messages que Kafka contient et que la requête n'a pas encore lus (query_topic:spark_kafka_lag:sum,
kpis.yml).

Utilisation, dans main() avant de démarrer les requêtes : stream_metrics.install(spark)
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 9108


def processed_offsets(sources) -> dict[tuple[str, int], int]:
    """(topic, partition) -> prochain offset à lire, à partir des `sources` d'une progression de requête (sources Kafka
    seulement).

    Chaque source est un dict ou un SourceProgress pyspark ; son endOffset est un objet JSON {"topic": {"0": 12, ...}},
    en chaîne ou déjà parsé. Les autres sources (rate, fichiers) sont ignorées.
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
                if int(offset) >= 0:  # -1 / -2 : dernier / premier, pas une vraie position
                    offsets[(topic, int(partition))] = int(offset)
    return offsets


class OffsetStore:
    """Derniers offsets traités de chaque requête de ce job, partagés par le listener et le thread HTTP."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._offsets: dict[tuple[str, str, int], int] = {}

    def update(self, query: str, offsets: dict[tuple[str, int], int]) -> None:
        with self._lock:
            for (topic, partition), offset in offsets.items():
                self._offsets[(query, topic, partition)] = offset

    def render(self) -> str:
        """Format texte de Prometheus."""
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
    """Un StreamingQueryListener qui enregistre les offsets de chaque progression (pyspark importé ici, pas en haut)."""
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
    """Sert GET /metrics dans un thread démon ; renvoie le serveur (port 0 = n'importe quel port libre, pour les
    tests)."""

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

        def log_message(self, *args) -> None:  # une ligne par scrape toutes les 5 s noierait les logs du job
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
