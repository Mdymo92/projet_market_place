# Data track (Ilyes)

| Folder | Content |
| --- | --- |
| `dashboard-api/` | FastAPI service behind Kong for tabs 1, 4 and 5: reads the lake (consumption zone), the Stock API, the catalog and Prometheus, never a service database |
| `generator/` | Event generator: clicks and shipments to Kafka, `MODE=black_friday` for x10 traffic. Orders, payments and stock moves come from the services (Saga) |
| `kafka/` | Topic creation script (run by the `kafka-init` container) |
| `spark/` | Spark settings, `submit.sh`, jobs (`jobs/`) and their tests on a local Spark (`tests/`): Kafka to raw and KPIs + alerts (streaming), PostgreSQL and MongoDB to raw, raw to staging to curated to consumption (batch) |
| `lake/` | Zones and rules, quality checks, data catalog, `tools/` image that creates the MinIO buckets |
| `sources/` | Raw source files and how they were imported (`make catalog`) |

## Lake batch (volet 2)

`make lake` runs, in order (each also has its own target). Three sources of three kinds: PostgreSQL (structured, batch), MongoDB (semi-structured, batch), Kafka (events, streaming).

| Job | From | To |
| --- | --- | --- |
| `batch_postgres_to_raw.py` (`make lake-extract`) | 8 tables of orders, inventory, payments (role `analytics_reader`) | `raw/postgres/<schema>/<table>`, append-only snapshots |
| `batch_mongo_to_raw.py` (`make lake-extract-catalog`) | MongoDB `market.catalog` (user `analytics_reader`, role `read`), MongoDB Spark connector | `raw/mongo/catalog`, append-only snapshots, each document kept whole as JSON |
| `raw_to_staging.py` (`make lake-staging`) | `raw/events`, `raw/postgres`, `raw/mongo` | `staging/...` typed, checked against the contracts and the Mongo validator, deduplicated, email hashed; bad rows in `quarantine/...` |
| `staging_to_curated.py` (`make lake-curated`) | staging | `curated/orders`, `order_lines`, `stock_daily`, `sessions`, `session_products`, `shipments`, `products` |
| `curated_to_consumption.py` (`make lake-consumption`) | curated | `consumption/kpis_daily`, `orders_hourly`, `warehouse_fill_daily`, `top_products_daily`, `sales_by_category_daily` (PostgreSQL lines x MongoDB catalog), `product_similarity` ("souris similaires": specs x co-views x co-purchases, `docs/recommandations.md`) |

`kafka_to_raw.py` (container `spark-streaming`, always on) writes every topic except `alerts` to `raw/events`. Details and rules: `data/lake/README.md`.

Windows (no make): each target is one `docker compose` line, for example
`docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw`.

The read-only MongoDB user `analytics_reader` is made by `services/catalog-service/mongo/02_analytics_reader.js`, on a fresh volume and again on every start by the one-shot service `mongo-users` (the batch waits for it). An older volume, or a password changed in `.env`, therefore heals itself: the script creates the user when missing, otherwise sets its password and role from `.env`. By hand: `docker compose up mongo-users` (then `docker compose logs mongo-users`).

## Dashboard API

Contract: `contracts/openapi/dashboard.yaml`. Days are French days (`?day=YYYY-MM-DD`, today by default).

| Route | Roles | Data |
| --- | --- | --- |
| `/v1/dashboard/summary`, `/daily`, `/hourly-orders`, `/top-products` | admin, analyst, logistics, catalog_manager | lake (batch); `data_as_of` says how fresh |
| `/v1/dashboard/realtime` | same | KPIs per minute from `spark-alerts` |
| `/v1/dashboard/products/{id}/similar` | every signed-in role (`catalog:read`), customers included | `consumption/product_similarity`, minus the products archived since the batch (catalog) |
| `/v1/dashboard/low-stock`, `/warehouses` | admin, analyst, logistics | Stock API, live |
| `/v1/dashboard/alerts`, `/alerts/stream` (SSE) | admin, analyst, logistics | `consumption/alerts`, Kafka topic `alerts` |
| `/v1/dashboard/services-health` | admin | Prometheus |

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

Alerts have a deterministic `alert_id` (type + what + when). Only alerts never seen are published on the Kafka topic `alerts` (contract `contracts/events/alert.json`), then appended to `consumption/alerts`: Kafka first, so an alert is never stored without being published; a replay can publish one twice at worst, and consumers drop a known `alert_id`. The job keeps the stored `alert_id`s in memory (read once at start) instead of reading the table back at every save, and compacts the table (`OPTIMIZE`) at start and every 100 appends: with ~1,500 small files, reading it back made each micro-batch last 40-85 s and the Kafka lag passed 100 s on a laptop. The Dashboard API serves the history (`GET /v1/dashboard/alerts`) and pushes live alerts to the browser with Server-Sent Events (`GET /v1/dashboard/alerts/stream`, a Kafka consumer per client; Kong does not buffer this route).

Every batch job prints how long each table took (`… in 1.2s (250 rows/s)`) and the run logs keep it; `data/lake/tools/lake_perf.py` and `docs/performance.md` turn that into indicators.

Latency is measured, not guessed: each minute stores the average and max time from event to Kafka, each alert its `latency_ms` (event time to detection). The smoke test prints both. Last full run: event to Kafka under 1 ms; `warehouse_saturation` at once, `order_spike` about 1 min (the minute must fill), `abandoned_cart` about 4 min (2 min without activity + 2 min watermark, by design).

## Tests

- `data/spark/tests`: every transform on a local Spark with hand-made rows (`pip install -r data/spark/requirements-test.txt`, Java 17+), run by the CI job `lake-jobs`.
- `data/dashboard-api/tests`: the routes on a small Delta lake written on disk, fake Stock API, catalog and Kafka.
- `ci/smoke-test.sh`: the whole chain on the real stack (lake totals equal PostgreSQL, alerts, SSE through Kong, a black friday).
