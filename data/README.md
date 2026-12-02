# Data track (Ilyes)

| Folder | Content |
| --- | --- |
| `dashboard-api/` | FastAPI service behind Kong for the 5 tabs: reads the lake (consumption zone), the Stock API and Prometheus, never a service database |
| `generator/` | Event generator: clicks, orders, payments, stock moves to Kafka |
| `kafka/` | Topic creation script (run by the `kafka-init` container) |
| `spark/` | Spark settings and jobs: Kafka to raw and KPIs + alerts (streaming), PostgreSQL to raw, raw to staging to curated to consumption (batch) |
| `lake/` | Zones and rules, quality checks, data catalog, `tools/` image that creates the MinIO buckets |
| `sources/` | Raw source files and how they were imported (`make catalog`) |

## Real time (volet 4)

`spark-alerts` (always on, `data/spark/jobs/streaming_alerts.py`) reads Kafka directly, with the schemas of the event contracts:

| What | How | Where |
| --- | --- | --- |
| KPIs per minute | 1-minute tumbling windows on event time, watermark 2 min, update mode (open windows updated every 10 s) | `consumption/realtime_kpis`, `GET /v1/dashboard/realtime` |
| `order_spike` | checkouts + orders in one minute above `ORDER_SPIKE_PER_MIN` (200; normal traffic is about 70, `make black-friday` about 750) | alerts |
| `payment_failure` | more than 20 % failed payments in a minute, at least 5 payments | alerts |
| `abandoned_cart` | session windows (gap 2 min): an identified customer added to cart, no checkout | alerts |
| `low_stock` | a stock event leaves a product line at 5 units or less | alerts |
| `warehouse_saturation` | stock / capacity above 90 %: PostgreSQL snapshot at start (read-only role) + every stock delta | alerts |

Alerts have a deterministic `alert_id` (type + what + when): a replayed micro-batch adds nothing twice. New alerts are stored in `consumption/alerts` (MERGE on alert_id) and published on the Kafka topic `alerts` (contract `contracts/events/alert.json`). The Dashboard API serves the history (`GET /v1/dashboard/alerts`) and pushes live alerts to the browser with Server-Sent Events (`GET /v1/dashboard/alerts/stream`, a Kafka consumer per client; Kong does not buffer this route).

Latency is measured, not guessed: each minute stores the average and max time from event to Kafka, each alert its `latency_ms` (event time to detection). The smoke test prints both.
