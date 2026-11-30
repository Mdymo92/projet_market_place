# ADR-007: One self-contained folder per service, SQLAlchemy and Alembic

- Status: accepted
- Date: 2026-11-30
- Owner: Philip (services), Ilyes (data/)

## Context

The teacher gave a reference layout: a repo with `services/<name>-service`, `data/`, `ui/`, `ci/`, and inside each Python service `app/{routers,schemas,services,clients,repositories,models,security,core,exceptions}` with its own `Dockerfile`, `requirements.txt` and `tests/`.
Our first scaffold had one shared library (`services/common`) installed in every image, one shared Dockerfile, and tables created by SQL scripts run once by PostgreSQL at first start.

## Options considered

| Option | For | Against |
| --- | --- | --- |
| Keep the shared library | One copy of JWT, RBAC, errors, logs | Every service depends on it: a change rebuilds and redeploys all services; not the layout asked |
| Copy the kit in each service, check copies are equal | Each service builds and runs alone; matches the reference layout | Same code six times |
| Tables in `db/postgres/init` SQL | Simple | Run only on an empty volume; no way to change a table without dropping data |
| SQLAlchemy models + Alembic migrations per service | Versioned schema changes, run at start; each service owns its schema | One more tool to learn |

## Decision

- Each service is a self-contained folder with the layer layout above, its own `Dockerfile`, `requirements.txt`, `.env.example`, `start.sh` and `tests/`.
- The small kit (`core/logging.py`, `core/observability.py`, `security/`, `exceptions/`, `clients/resilience.py`) is copied in each service. The reference copy lives in `services/orders-service`; `scripts/sync_service_kit.py` copies it, and `ci/tests/test_service_kit.py` fails if a copy differs.
- SQL services use SQLAlchemy 2.0 (psycopg 3) and Alembic. The version table lives in the service's own schema. `start.sh` runs `alembic upgrade head`, then the seed if the tables are empty, then uvicorn.
- `db/postgres/init` only creates roles and schemas (the database admin's job); partitions and constraints stay in SQL inside the first migration.
- The data track lives in `data/` (dashboard API, generator, Kafka, Spark, lake, sources), the React app in `ui/`, the end-to-end checks in `ci/`. Workflows stay in `.github/workflows` because GitHub only reads them there; they call the scripts in `ci/`.

## Consequences

- A service can be built, tested (`cd services/x && pytest`) and deployed alone; `scripts/test_all.sh` runs them all.
- Changing the RBAC matrix means editing one file and running the sync script; the CI catches a forgotten sync.
- A schema change is a new Alembic revision, reviewed like code. The CI runs every migration and seed twice on a real PostgreSQL to check they are idempotent.
