# ADR-003: A read-only analytics role on the business schemas

- Status: accepted (2026-12-03)
- Date: 2026-11-13
- Owner: Ilyes

## Context

The rule is "a service never reads another service's tables". The Spark batch extraction to the lake needs to read orders, stock and payments in bulk (volet 2 requires batch ingestion).

## Options considered

| Option | For | Against |
| --- | --- | --- |
| Call each service API | Respects the rule fully | Batch extraction of millions of rows through REST is slow |
| CDC (Debezium) into Kafka | Clean, real time | One more component to run and explain |
| Read-only role `analytics_reader` | Simple, fast, no write possible, no access to `auth` | Analytics depends on the internal table layout |

## Decision

A role `analytics_reader` with `SELECT` only on `orders`, `inventory` and `payments`, never on `auth`, used **only** by two data platform jobs: the Spark JDBC batch extraction to the raw zone, and the start-up snapshot of warehouse stock and capacity in `spark-alerts`. These are data platform jobs, not services. The dashboard API reads the remaining stock through the Stock API, as the brief requires; services keep strict isolation.

## Consequences

- Schema changes in a service can break a batch job: covered by the quality checks in the staging zone.
- No application service uses this role: the services keep strict isolation (checked by the CI).
- Target design: CDC (Debezium reading the PostgreSQL log into Kafka). The lake would then have a single way in (Kafka to raw) and would not depend on the table layout. Not built for the prototype: one more component to run and explain, for a gain that does not show on demo volumes. Explained in `docs/architecture/justification.md` (Spark batch).
