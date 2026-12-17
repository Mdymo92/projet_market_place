"""Offsets des requêtes de streaming exposés à Prometheus (stream_metrics.py), pour pouvoir mesurer le lag de Spark."""

import json
import time
import urllib.request
from types import SimpleNamespace

from conftest import load_job

sm = load_job("stream_metrics")

# une source Kafka telle que Spark l'écrit dans une progression de requête (StreamingQueryProgress.json)
KAFKA = {
    "description": "KafkaV2[Subscribe[clicks,orders]]",
    "startOffset": {"clicks": {"0": 90, "1": 40}, "orders": {"0": 7}},
    "endOffset": {"clicks": {"0": 120, "1": 45}, "orders": {"0": 9}},
    "latestOffset": {"clicks": {"0": 150, "1": 45}, "orders": {"0": 9}},
}


def test_reads_the_end_offset_of_each_partition():
    assert sm.processed_offsets([KAFKA]) == {("clicks", 0): 120, ("clicks", 1): 45, ("orders", 0): 9}


def test_end_offset_given_as_a_json_string_like_pyspark_does():
    source = SimpleNamespace(description=KAFKA["description"], endOffset=json.dumps(KAFKA["endOffset"]))
    assert sm.processed_offsets([source])[("clicks", 0)] == 120


def test_other_sources_and_symbolic_offsets_are_skipped():
    rate = {"description": "RateStreamV2[rowsPerSecond=1]", "endOffset": "12"}
    first_batch = {"description": "KafkaV2[Subscribe[alerts]]", "endOffset": {"alerts": {"0": -1}}}
    assert sm.processed_offsets([rate, first_batch, {"description": "KafkaV2", "endOffset": "not json"}]) == {}
    assert sm.processed_offsets(None) == {}


def test_prometheus_text_has_one_sample_per_query_topic_partition():
    store = sm.OffsetStore()
    store.update("kafka_to_raw", {("clicks", 0): 120, ("clicks", 1): 45})
    store.update("alerts_kpis", {("clicks", 0): 118})
    store.update("kafka_to_raw", {("clicks", 0): 130})  # un batch suivant remplace la position
    lines = [line for line in store.render().splitlines() if not line.startswith("#")]
    assert lines == [
        'spark_kafka_processed_offset{query="alerts_kpis",topic="clicks",partition="0"} 118',
        'spark_kafka_processed_offset{query="kafka_to_raw",topic="clicks",partition="0"} 130',
        'spark_kafka_processed_offset{query="kafka_to_raw",topic="clicks",partition="1"} 45',
    ]
    assert "# TYPE spark_kafka_processed_offset gauge" in store.render()


def test_served_over_http_for_prometheus():
    store = sm.OffsetStore()
    store.update("kafka_to_raw", {("orders", 2): 7})
    server = sm.serve(store, port=0)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with urllib.request.urlopen(f"{url}/metrics", timeout=5) as r:
            assert r.status == 200
            assert 'query="kafka_to_raw",topic="orders",partition="2"} 7' in r.read().decode()
        try:
            urllib.request.urlopen(f"{url}/other", timeout=5)
            raise AssertionError("only /metrics is served")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        server.shutdown()


def test_the_listener_receives_the_progress_of_a_real_query(spark):
    seen = []

    class Store(sm.OffsetStore):
        def update(self, query, offsets):
            seen.append((query, offsets))

    spark.streams.addListener(sm.make_listener(Store()))
    query = (
        spark.readStream.format("rate")
        .option("rowsPerSecond", 5)
        .load()
        .writeStream.format("noop")
        .queryName("rate_test")
        .trigger(processingTime="1 second")
        .start()
    )
    try:
        deadline = time.time() + 60
        while not seen and time.time() < deadline:
            time.sleep(0.5)
    finally:
        query.stop()
    assert seen, "onQueryProgress was never called"
    assert seen[0] == ("rate_test", {})  # le nom de la requête elle-même ; une source rate n'a pas d'offsets Kafka
