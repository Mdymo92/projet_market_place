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
| `data/spark/jobs/raw_to_staging.py` (`make lake-staging`, optional `args="--since 2026-12-01"`) | `staging/events/<topic>/event_date=…`, `staging/postgres/<schema>/<table>/snapshot_date=…`, bad rows in `quarantine/…`, counts in `staging/_runs` | done |

The batch extract reads 8 tables of the orders, inventory and payments schemas with the read-only role `analytics_reader` (never auth, never the idempotency cache). Each run appends a full snapshot tagged with `_batch_id`, `_extracted_at` and `_source`; nothing in raw is ever rewritten, and staging keeps the latest snapshot of the day. A table that fails is reported and the job exits 1, without stopping the other tables.

### raw -> staging

- **Events**: each topic is parsed with the JSON schema of its contract (`contracts/events/`, mounted read-only in the Spark container), so the lake follows the contracts without a second copy of the schema. Checks come from the contract (event_id, event_type in the enum, occurred_at, required fields, enums, minimums) plus a few business rules (amounts >= 0). Deduplicated on `event_id`, within the run and across runs (Delta MERGE, insert when new).
- **PostgreSQL snapshots**: the last snapshot of each day; checks on keys (missing or duplicated), amounts and quantities. The customer email becomes `email_hash` = SHA-256(`LAKE_HASH_SALT` + lowercase trimmed email) and the name is dropped: personal data stays in raw only. Without a salt the job refuses to stage customers.
- **Quarantine**: every rejected row with the list of failed checks and its raw text, so it can be replayed once fixed. Nothing is silently dropped: read = valid + quarantined + duplicates.
- Tested on a local Spark (`data/spark/tests`, run by the `lake-jobs` CI job): each check, the dedup, the hash and the snapshot choice fail the tests when removed.

Planned files:
- `data/spark/jobs/staging_to_curated.py`, `curated_to_consumption.py`
- `data/lake/quality/checks.py`: nulls, duplicates, ranges, referential checks; writes a quality report
- `catalog.yaml`: one entry per dataset (source, owner, zone, last update), updated by each job
