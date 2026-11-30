# Data track (Ilyes)

| Folder | Content |
| --- | --- |
| `dashboard-api/` | FastAPI service behind Kong for the 5 tabs: reads the lake (consumption zone), the Stock API and Prometheus, never a service database |
| `generator/` | Event generator: clicks, orders, payments, stock moves to Kafka |
| `kafka/` | Topic creation script (run by the `kafka-init` container) |
| `spark/` | Spark settings and jobs: Kafka to raw (streaming), raw to staging to curated to consumption (batch) |
| `lake/` | Zones and rules, quality checks, data catalog, `tools/` image that creates the MinIO buckets |
| `sources/` | Raw source files and how they were imported (`make catalog`) |
