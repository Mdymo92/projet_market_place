# ADR-004: Delta Lake on MinIO, organised in four zones

- Status: accepted (2026-12-16)
- Date: 2026-11-13
- Owner: Ilyes
- Volet: 2 (Data Lake & Lakehouse)

## Context

Events arrive continuously from Kafka and operational data is extracted in batch from PostgreSQL. Analysts need clean, queryable tables; logistics needs fill rates within seconds. Files must never be half written, and we must be able to go back to an older version of a table. Personal data (customer email) must not reach the analytical zones in clear.

## Options considered

| Option | For | Against |
| --- | --- | --- |
| Plain Parquet files on MinIO | Simple, columnar | No transactions: a crashed job leaves partial files; no history |
| Delta Lake on MinIO | ACID commits, time travel, MERGE, idempotent streaming sink, native in Spark | Small files need periodic compaction |
| Apache Iceberg on MinIO | Same guarantees, engine-neutral | Needs a catalog service; less direct with our Spark setup |

## Decision

Delta Lake on MinIO (S3 API), four buckets:

- **raw**: data as received, append only, never modified;
- **staging**: typed, deduplicated on `event_id`, quality checks, failed rows to `quarantine`, email replaced by a salted SHA-256 hash;
- **curated**: joined business tables;
- **consumption**: aggregates for the dashboard.

A row moves to the next zone only after the checks of that zone pass. Each table written by a job has a sheet in the data catalog `data/lake/catalogue/` (source, job, partition, columns, checks, personal data, readers); `ci/tests/test_data_catalog.py` fails when a job writes a table without one.

## Consequences

- Delta + Spark checkpoint gives exactly-once writes into the lake (see ADR-006).
- Time travel is shown in the demo (`VERSION AS OF`).
- Streaming creates many small files. `consumption/alerts` is compacted (`OPTIMIZE`) by the streaming job at start and every 100 appends (its ~1,500 small files made each micro-batch last 40-85 s). Curated and consumption are rewritten whole by each batch run, so they stay compact. Raw is not compacted yet: a daily `OPTIMIZE` is the next step, and the Grafana panel of Delta file counts shows when it is needed.
- Plan B: Iceberg, if a shared catalog with another engine becomes necessary.

## Update 2026-11-30: MinIO images

The `minio/minio` and `minio/mc` images were removed from Docker Hub and quay.io in September 2026 (the project was archived). We keep MinIO, as the brief asks, with:

- `cgr.dev/chainguard/minio:latest`: MinIO rebuilt from source by Chainguard, free; only the `latest` tag is free, so the version is not pinned;
- `lake/tools`: a small Python image (boto3) that creates the zone buckets and lists objects, replacing `mc`.

Plan B if the Chainguard image changes: the `pgsty/silo` fork, or another S3-compatible store (Garage, SeaweedFS); the code only uses the S3 API.
