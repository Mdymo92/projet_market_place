# Market platform: conventions for humans and AI assistants

EFREI final project, two people: Ilyes (data track: lake, Kafka, Spark, dashboard API, tabs 1 and 4) and Philip (platform track: PostgreSQL, MongoDB, services, Kong, tabs 2 and 3).

## Stack (do not change without an ADR)

Python 3.12, FastAPI, Ariadne (GraphQL, schema first), SQLAlchemy 2.0 + Alembic (psycopg 3), pymongo, PostgreSQL 16, MongoDB 7, Kafka 3.8 (KRaft), Spark 3.5 + Delta 3.2, MinIO, Kong 3.7 DB-less, Prometheus, Grafana, OpenTelemetry, Jaeger, Loki. Frontend: React + Vite + TypeScript.

## Rules

- **Contract first.** Edit `contracts/openapi/*.yaml`, `contracts/graphql/schema.graphql` or `contracts/events/*.json` before the code. `ci/tests/test_contracts.py` checks the contracts; each service's `tests/test_contract.py` checks that its OpenAPI paths exist.
- **Security.** Every route uses `Depends(require("<action>"))` from `app.security`. Add new actions to `app/security/rbac.py` in orders-service, run `python scripts/sync_service_kit.py`, and update `docs/rbac.md`.
- **Data isolation.** A service only uses its own PostgreSQL role and schema. Never query another schema; call the other service's API.
- **Money in integer cents.** Never floats.
- **Idempotency.** Every POST that changes state takes an `Idempotency-Key` header.
- **Outbound HTTP** only through `app.clients.resilience.ResilientClient`.
- **Events** carry `event_id`, `event_type`, `occurred_at`, `producer`, `payload`, and are validated against `contracts/events/`.
- **No secrets** in code or config: environment variables from `.env`.
- **Lake.** Never modify the raw zone. Everything else in Delta format, partitioned by date. Rejected rows go to `quarantine/` with their reasons, never silently dropped. Personal data (customer email, name) stays in raw: staging keeps only a salted hash (`LAKE_HASH_SALT`).
- **Time.** Timestamps are stored in UTC; days and hours shown to people are French ones (`LAKE_TZ=Europe/Paris`).

## Layout (ADR-007)

- `services/<name>-service/` and `data/dashboard-api/`: self-contained services, each with `app/{core,routers,schemas,services,repositories,models,clients,security,exceptions}`, `tests/`, `Dockerfile`, `requirements.txt`.
- Layers: a router only calls a service; a service holds the business rules and calls repositories and clients; only repositories touch the database.
- The kit (`core/logging.py`, `core/observability.py`, `security/`, `exceptions/`, `clients/resilience.py`) is copied in each service. Edit it in `services/orders-service`, then `python scripts/sync_service_kit.py`; `ci/tests/test_service_kit.py` fails if the copies differ.
- SQL schema changes: a new Alembic revision in the service (`alembic revision -m "..."`), never an edit of `db/postgres/init` (roles and schemas only).
- Data track: `data/` (dashboard-api, generator, kafka, spark, lake, sources). See `data/README.md` and `data/lake/README.md`.
- Spark jobs (`data/spark/jobs/`): pure transform functions (DataFrame in, DataFrame out) tested on a local Spark in `data/spark/tests`; reading and writing Delta/Kafka only in `main()`. They run in the `apache/spark` image, so **Python 3.10** (no `datetime.UTC`; `ci/tests/test_lake_jobs.py` checks). Batch jobs run with `sh /app/spark/submit.sh <job>` in the `spark-batch` container.
- The Dashboard API reads the lake with `deltalake` (no Spark), live stock only through the Stock API with the caller's token, product names from the catalog.
- UI (`ui/`, see `ui/README.md`): React + Vite + TypeScript on port 5173, talks only to Kong (`http://localhost:8000`, CORS allowed for 5173) through `src/api.ts`, keeps the token in memory, shows the tabs the role may open (`src/lib/rbac.ts`, from `docs/rbac.md`); visitors and customers get the shop instead (`src/pages/Shop.tsx`). Live alerts: SSE read with `fetch()` (EventSource cannot send the JWT header). No chart library: plain SVG.

## Commands

```bash
make up / make up-core / make down / make clean
make seed            # test users again; auth-service already creates them at every start (one per role + customer client36@example.com), passwords in .env
make lake            # batch chain: lake-extract, lake-extract-catalog, lake-staging, lake-curated, lake-consumption
make black-friday    # 90 s of x10 traffic: the streaming job raises order_spike alerts
make test            # each service, data/spark/tests, then ci/tests, no Docker needed
make smoke           # full stack end-to-end checks (ci/smoke-test.sh), also run by GitHub Actions
make load            # k6 load test of the Saga (60 s), then integrity rules in SQL (ci/load)
make lint / make fmt
make ui / make ui-test # web app dev server on :5173 / lint, type check, tests, build
make catalog         # rebuild the 198 gaming mice and the seeds from data/sources
```

Spark tests need `pip install -r data/spark/requirements-test.txt` and Java 17+; without them they are skipped locally (CI job `lake-jobs` runs them).

## Gotchas

- Tokens live 15 minutes: long scripts log in again (see `login()` in `ci/smoke-test.sh`).
- Kong re-resolves service names every 5 s (`KONG_DNS_VALID_TTL`): a recreated container gets a new IP.
- Kong reaches the two orders-service instances by fixed IP (10.213.200.11 and .12, network `market` 10.213.0.0/16), not by name: Kong 3.7 retries a failed DNS name only every 30 s. An existing stack needs `make down` once (or `docker compose --profile data --profile obs --profile ui --profile load down --remove-orphans` on Windows: every profile, else the data/obs/ui containers keep the old network and Kafka fails with `UnknownHostException: kafka`).
- Kong runs 2 workers (`KONG_NGINX_WORKER_PROCESSES`): one per CPU did not fit in its 384 MB on a many-core laptop (workers killed by signal 9, empty replies).
- `minio/minio` images left Docker Hub: MinIO is `cgr.dev/chainguard/minio`, buckets are made by `data/lake/tools` (ADR-004).
- The generator only sends clicks and shipments; order, payment and stock events come from the services (Saga), through an outbox table per service (`app/core/events.py`): write the event with `add_event()` in the same transaction as the change, never send to Kafka from a request.
- Async routes must not hold a database connection while awaiting another service (`release_connection()` in orders-service): the pool would run dry under load.

## Status

`README.md` (table "Status") says what is done; the team tracker is the shared sheet "Market : suivi des étapes".

## Working with AI

- One small task per request (one route, one job, one test file), then run the tests and commit.
- Generate code from the contracts, never the other way round.
- AI-written tests must fail when the code is broken on purpose.
- Before merging, the author must be able to explain every block to the jury.
- Log notable generations in `docs/ai-usage.md` (what was generated, what we changed).

## Git

- Branches from `develop`, PR into `develop`, reviewed by the other person. `main` = what we present.
- Commit messages in English, imperative: `Add stock reservation endpoint`.
- Commits are authored by the person (Ilyes: GitHub `Mdymo92`), without an AI co-author line.
