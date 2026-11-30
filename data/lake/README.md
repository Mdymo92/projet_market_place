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

The batch extract reads 8 tables of the orders, inventory and payments schemas with the read-only role `analytics_reader` (never auth, never the idempotency cache). Each run appends a full snapshot tagged with `_batch_id`, `_extracted_at` and `_source`; nothing in raw is ever rewritten, and staging keeps the latest snapshot of the day. A table that fails is reported and the job exits 1, without stopping the other tables.

Planned files:
- `data/spark/jobs/raw_to_staging.py`, `staging_to_curated.py`, `curated_to_consumption.py`
- `data/lake/quality/checks.py`: nulls, duplicates, ranges, referential checks; writes a quality report
- `catalog.yaml`: one entry per dataset (source, owner, zone, last update), updated by each job
