# AI usage log

Kept for the dossier: what was generated with an AI assistant, and what we checked or changed.

| Date | Part | Generated | Checked / changed by us |
| --- | --- | --- | --- |
| 2026-12-02 | Lake curated and consumption | `staging_to_curated.py` (5 tables) and `curated_to_consumption.py` (4 KPI tables), make targets, end-to-end Spark test with hand-computed numbers | Broke the revenue rule, the Paris time zone, the abandoned carts and the shipped filter on purpose: 5 tests failed. Smoke test compares lake totals with PostgreSQL |
| 2026-12-01 | Lake staging | `raw_to_staging.py`: schemas and checks read from the event contracts, dedup on event_id with Delta MERGE, last snapshot per day, salted email hash, quarantine with reasons; Spark tests and `lake-jobs` CI job | Broke the dedup, the salt and the duplicate-key check on purpose: 3 tests failed. Fixed two bugs the tests found (broken JSON parsed as NULLs, local time zone) |
| 2026-11-30 | Lake batch extract | `batch_postgres_to_raw.py` (Spark JDBC, analytics_reader, append-only snapshots, run log), `spark-batch` service, `make lake-extract` | Tests without Spark on tables, role and paths; smoke test runs the job and checks 8/8 tables, 60 orders, 594 stock lines |
| 2026-11-30 | Customer role | Teacher's note: role `customer`, `POST /v1/auth/register`, public catalog reads (Kong anonymous consumer), orders list/detail with "own orders only", customer linked by `customers.user_id` (Alembic 0002) | Unit tests break when the ownership filter is removed; smoke test checks sign-up, 401, 403 and the 3 orders of the demo customer |
| 2026-11-30 | Repo structure | Move to the teacher's layout: `*-service` folders with layers, kit copied per service, SQLAlchemy models, Alembic migrations, `data/`, `ui/`, `ci/` (ADR-007) | Migrations and seeds run on PostgreSQL 16 (60 orders, 594 stock lines, isolation kept); 59 tests pass; full smoke test on GitHub Actions |
| 2026-11-30 | Catalog seed | `scripts/import_mice.py`: spreadsheet to Mongo JSON, PostgreSQL seed, generator prices | Checked on PostgreSQL 16: 198 products, fill rates 62/78/93 %, totals match order lines; consistency tests added |
| 2026-11-13 | Whole repo | Initial scaffold: compose, configs, SQL, contracts, auth service, common lib, tests, CI | SQL scripts run on PostgreSQL 16; unit tests pass; to review together before merge |
