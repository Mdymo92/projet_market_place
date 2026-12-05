# Data Lake (volet 2)

MinIO buckets, one per zone, all tables in Delta Lake format.

| Zone | Bucket | Content | Rule to enter |
| --- | --- | --- | --- |
| raw | `raw` | Kafka events and batch extracts, as received | Nothing is changed or deleted |
| staging | `staging` | Typed, deduplicated on `event_id`, customer email hashed (SHA-256 + salt) | Passes the quality checks, else goes to `quarantine` |
| curated | `curated` | Joined business tables (orders with lines and products, stock history) | Business rules applied |
| consumption | `consumption` | Aggregates read by the dashboard (KPIs per day and hour, alerts, fill rates) | Built for one use |

Also: `quarantine` (rows that failed a check, with the reason), `checkpoints` (Spark streaming state), `backups`.

## Jobs

| Job | Into | Status |
| --- | --- | --- |
| `data/spark/jobs/kafka_to_raw.py` (streaming, always on) | `raw/events/topic=…/ingest_date=…` | done |
| `data/spark/jobs/batch_postgres_to_raw.py` (`make lake-extract`) | `raw/postgres/<schema>/<table>/ingest_date=…`, run log in `raw/postgres/_runs` | done |
| `data/spark/jobs/staging_to_curated.py` (`make lake-curated`) | `curated/orders`, `order_lines`, `stock_daily`, `sessions`, `shipments` | done |
| `data/spark/jobs/curated_to_consumption.py` (`make lake-consumption`) | `consumption/kpis_daily`, `orders_hourly`, `warehouse_fill_daily`, `top_products_daily` | done |
| `data/spark/jobs/batch_mongo_to_raw.py` (`make lake-extract-catalog`) | `raw/mongo/catalog/ingest_date=…`, run log in `raw/mongo/_runs` | done |
| `data/spark/jobs/raw_to_staging.py` (`make lake-staging`, optional `args="--since 2026-12-01"`) | `staging/events/<topic>/event_date=…`, `staging/postgres/<schema>/<table>/snapshot_date=…`, bad rows in `quarantine/…`, counts in `staging/_runs` (read, valid, quarantined, duplicates, written) | done |

The batch extract reads 8 tables of the orders, inventory and payments schemas with the read-only role `analytics_reader` (never auth, never the idempotency cache). Each run appends a full snapshot tagged with `_batch_id`, `_extracted_at` and `_source`; nothing in raw is ever rewritten, and staging keeps the latest snapshot of the day. A table that fails is reported and the job exits 1, without stopping the other tables.

### raw -> staging

- **Events**: each topic is parsed with the JSON schema of its contract (`contracts/events/`, mounted read-only in the Spark container), so the lake follows the contracts without a second copy of the schema. Checks come from the contract (event_id, event_type in the enum, occurred_at, required fields, enums, minimums) plus a few business rules (amounts >= 0). Deduplicated on `event_id`, within the run and across runs (Delta MERGE, insert when new).
- **PostgreSQL snapshots**: the last snapshot of each day; checks on keys (missing or duplicated), amounts and quantities. The customer email becomes `email_hash` = SHA-256(`LAKE_HASH_SALT` + lowercase trimmed email) and the name is dropped: personal data stays in raw only. Without a salt the job refuses to stage customers.
- **MongoDB catalog**: the last snapshot of each day. Each document is parsed with the fields of the collection validator (`01_catalog.js`); the free `attributes` stay as JSON text and the ones the analyses need become typed columns (`brand`, `connection`, `weight_g`, `dpi_max`, `polling_rate_hz`, `buttons`, `sensor`, `sensor_type`, `grips`), plus `attribute_keys` (which keys this product has). Checks: the validator's (product_id, name, category, price, status, unique product_id) and the typed attributes (a weight or a DPI, when present, is a positive number). A missing attribute is not an error.
- **Quarantine**: every rejected row with the list of failed checks and its raw text, so it can be replayed once fixed. Nothing is silently dropped: read = valid + quarantined + duplicates.
- Tested on a local Spark (`data/spark/tests`, run by the `lake-jobs` CI job): each check, the dedup, the hash and the snapshot choice fail the tests when removed.

`make lake` runs the five batch jobs in order (PostgreSQL extract, MongoDB extract, staging, curated, consumption).

### staging -> curated -> consumption

- **Curated** holds the business entities, clean and joined: one row per order (customer hash, units, revenue or not), per order line (amount), per product and warehouse and day (stock with warehouse name and capacity), per visitor session (views, cart, checkout, abandoned cart), per shipment event, and per product of the MongoDB catalog (`products`, the product dimension).
- **Consumption** holds one table per need of the dashboard: daily KPIs (orders, revenue, average basket, failed payments, stockout rate, sessions, conversion rate, abandoned carts), orders and revenue per hour, warehouse fill rate with the 90 % saturation flag and units shipped, top 10 products of the day (with name, category and brand from MongoDB), and sales per day, category and brand (`sales_by_category_daily`: PostgreSQL order lines joined with the MongoDB catalog on `product_id`).
- **Two sources, one key**: `product_id` links PostgreSQL and MongoDB without a foreign key. The join is a left join, so a sold product missing from the catalog counts under `inconnu` instead of disappearing; the consumption job prints how many such products it found.
- Revenue counts the orders that are `paid`, `preparing` or `delivered`; `pending`, `payment_failed` and `cancelled` earn nothing. Amounts stay in integer cents.
- Days and hours are French ones (`LAKE_TZ=Europe/Paris`): an order at 23:30 UTC on the 30th counts on the 1st. Timestamps themselves stay in UTC.
- Both zones are rebuilt on each run (small volumes), partitioned by day. The smoke test checks that the lake totals equal PostgreSQL's (orders, orders placed, revenue).

Data catalog: `catalogue/` (in French), one sheet per table of every zone. `ci/tests/test_data_catalog.py` fails when a job writes a table without a sheet.

Quality: `docs/qualite-donnees.md` (in French) lists the rules per table and the objectives; `tools/lake_quality.py` builds the report from `staging/_runs` and the quarantine tables (`--check` fails when an objective is missed, the smoke test runs it after sending bad messages on purpose).
