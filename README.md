# Clic & Frag

Clic & Frag is a web shop of gaming mice (198 models). This repository is its data and e-commerce platform; the code and infrastructure keep the short name `market`.

What is done, what is left and why: [`docs/projet.md`](docs/projet.md) (French).

Data and e-commerce platform for Market (EFREI final project, Ilyes and Philip): PostgreSQL and MongoDB storage, a Delta Lake on MinIO, FastAPI and GraphQL microservices behind Kong, Kafka and Spark Structured Streaming, observability with Prometheus, Grafana, OpenTelemetry, Jaeger and Loki.

## Start

Requirements: Docker Desktop with about 10 GB of RAM for the full stack, `make`.

```bash
make up-all    # first run: creates .env from .env.example (change the passwords), starts everything
               # (core + data + obs + ui), waits for the auth service, then one test user per role
make ps
make lake      # fills the lake: KPIs of tabs 1 and 4
```

| What | URL |
| --- | --- |
| API gateway (all APIs) | http://localhost:8000 |
| Kafka UI | http://localhost:8080 |
| MinIO console | http://localhost:9001 |
| Grafana | http://localhost:3000 |
| Jaeger (traces) | http://localhost:16686 |
| Prometheus | http://localhost:9090 |
| Spark UI | http://localhost:4040 |

Quick check:

```bash
curl -s localhost:8000/v1/auth/login -H 'content-type: application/json' \
  -d '{"email":"analyst@market.local","password":"<SEED_ANALYST_PASSWORD>"}'
curl -i localhost:8000/v1/orders                                   # 401, no token
curl -i localhost:8000/v1/orders -H "Authorization: Bearer <token>" # analyst can read
```

## Layout

```
contracts/            OpenAPI (REST), GraphQL schema, Kafka event JSON schemas: written first
services/             one folder per microservice, each one self-contained (ADR-007)
  auth-service/         users, roles, JWT, refresh, service accounts
  orders-service/       orders, Saga
  stock-service/        warehouses, stock, reservations
  payment-service/      simulated payments
  catalog-service/      GraphQL on MongoDB (+ mongo/ init: validation, indexes, 198 mice)
data/                 data track
  dashboard-api/        API of the 5 tabs (lake, Stock API, Prometheus)
  generator/            event generator for Kafka
  kafka/                topic creation
  spark/                Spark Structured Streaming and batch jobs
  lake/                 zones, quality checks, data catalog, MinIO tool image
  sources/              raw source files (gaming mouse spec sheet)
db/postgres/          init/ (roles and schemas only), explain/ before-after demos
gateway/              Kong declarative config (JWT, rate limit, routes)
observability/        Prometheus, alerts, Grafana dashboards, OpenTelemetry collector, Loki
ui/                   React app (5 tabs)
ci/                   smoke test of the full stack, cross-service tests
scripts/              catalog import, test runner, kit sync, backups
docs/                 ADRs, RBAC matrix, architecture, dossier
```

Inside each Python service:

```
<name>-service/
  app/
    main.py             FastAPI app: routers, error handlers, metrics, traces
    core/               settings, logging, observability, database or Mongo connection
    routers/            HTTP (or GraphQL) layer: one file per resource
    schemas/            Pydantic models of requests and responses (from contracts/)
    services/           business logic
    repositories/       SQL or Mongo queries
    models/             SQLAlchemy tables
    clients/            calls to other services (ResilientClient)
    security/           JWT, RBAC matrix, require() dependency
    exceptions/         errors and handlers ({"detail", "code", "request_id"})
  alembic/              migrations of this service's schema (SQL services)
  tests/                tests of this service only
  Dockerfile  requirements.txt  .env.example  start.sh
```

## Status

| Part | State |
| --- | --- |
| docker-compose, Makefile, configs | done, to be run on a laptop |
| PostgreSQL roles and schemas, Alembic migrations per service (partitions, constraints), seed, EXPLAIN demo | done, tested |
| MongoDB catalog | done: 198 gaming mice from a community spec sheet (`data/sources/`) |
| Contracts (OpenAPI, GraphQL, events) | done |
| Auth service (login, refresh, customer sign-up, service accounts, users) | done, tested against PostgreSQL |
| Customers: public catalog, role customer, own orders only | done, tested |
| JWT + RBAC + 401/403 logging, resilience client | done, unit tested |
| Stock: warehouses fill rate, stock lines | done, tested |
| Orders list and detail | done, tested |
| Orders Saga (POST): reservations, payments, compensation, recovery after a failure, Kafka events (outbox) | done, tested (unit, load test `make load`, failure tests in the smoke test) |
| High availability: two orders-service instances behind a Kong upstream with health checks, outbox relay safe with several instances, failover test under load (`make failover`, `docs/haute-disponibilite.md`) | done, tested (outbox relays on PostgreSQL in CI, failover in the smoke test) |
| High availability of Kafka: 3 KRaft brokers, 3 replicas per partition, `min.insync.replicas=2`, producers `acks=all`; one broker stopped while orders flow (`make kafka-failover`, ADR-010) | done, tested (smoke test "Failure test 2b", Prometheus alerts tested in CI) |
| Catalog mutations: create (stock lines through the Stock API), update, archive, delete or archive if ordered (Orders API), `product_updated` events to Kafka (outbox in the MongoDB document) | done, unit tested (mongomock), smoke test section; full stack to check |
| Generator, Spark Kafka to raw | first version |
| Lake batch: PostgreSQL to raw, staging (checks, dedup, hashed email, quarantine), curated, consumption (`make lake`) | done, tested (local Spark + full stack) |
| Pipeline performance: indicators, objectives and last measures (`docs/performance.md`, `data/lake/tools/lake_perf.py`, smoke test section) | done, measured by the smoke test |
| Lake: MongoDB catalog to raw, staging, `curated/products`, `consumption/sales_by_category_daily` (`make lake-extract-catalog`) | done, tested on a local Spark; full stack to check |
| "Souris similaires": Spark blends specs (MongoDB), co-views (Kafka clicks) and co-purchases (PostgreSQL) into `consumption/product_similarity`, `GET /v1/dashboard/products/{id}/similar`, section in the tab 3 product sheet (`docs/recommandations.md`) | done, tested (local Spark, API, UI); full stack to check |
| Dashboard API: KPIs, hours, history, top products, low stock, warehouses, services health, alerts (+ live SSE), KPIs per minute | done, tested |
| Streaming KPIs per minute and 5 alert types (`spark-alerts`) | done, tested (local Spark + full stack with a black friday) |
| Data catalog: one sheet per lake table, in French (`data/lake/catalogue/`) | done, checked by `ci/tests/test_data_catalog.py` |
| Data quality: rules per table, objectives, report built from the lake (`docs/qualite-donnees.md`, `data/lake/tools/lake_quality.py`, smoke test sends bad messages on purpose) | done, checked by the smoke test |
| UI: login, tabs per role, tab 1 (KPIs, charts, live alerts) and tab 4 (warehouses, low stock, live alerts) | done, unit tested (`make ui-test`) |
| UI tab 2 (orders, Saga trace of each order, new order) and tab 3 (catalog search, product sheet, create / edit / archive / delete form) | done, unit tested (`make ui-test`); catalog writes wait for the catalog mutations |
| UI tab 5 (Observabilité, admin): 11 performance KPIs against their objectives, trends, services health; Grafana dashboard "KPIs de performance"; KPIs defined once as Prometheus recording rules (`observability/prometheus/kpis.yml`, `docs/performance.md` section 9) | done, unit tested; rules, dashboard and route checked by the smoke test |
| UI tab 6 (Accès & rôles, admin, bonus of the mock-up): rights matrix from `docs/rbac.md`, users, create a user, change roles | done, unit tested (`make ui-test`); checked in a browser against a mocked gateway |
| Indicators per role (brief, "Streaming et rôles"): Grafana dashboard "Temps réel par rôle", two indicators or more for each of the 5 roles, catalog mutation errors and price delay, Delta file sizes (`docs/performance.md` section 10) | done, tested (services, promtool, smoke test) |

## Tests

```bash
pip install -r requirements-dev.txt
make lint
make test      # each service's tests, then ci/tests (no Docker needed)
make smoke     # starts the whole platform and runs ci/smoke-test.sh (also run by GitHub Actions)
```

## Rules

- No secret in the repo: `.env` only (git-ignored).
- Contract first: change `contracts/` before the code.
- One PR per task, reviewed by the other person.
- See `CONTRIBUTING.md` for the conventions.
