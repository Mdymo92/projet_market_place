# CI scripts

| File | What |
| --- | --- |
| `smoke-test.sh` | Starts the whole platform (core, data, obs) and runs the end-to-end checks: 401/403, GraphQL catalog, stock, database isolation, MongoDB validation, Kafka, Spark to the lake, Prometheus targets. Writes `smoke-report.txt`. Run with `make smoke`; GitHub Actions runs it on every push |
| `smoke-test.ps1` | Same checks on Windows |
| `tests/` | Cross-service checks without Docker: contracts valid, RBAC matrix, kit identical in every service, seed data consistent |

The workflows themselves are in `.github/workflows/` (GitHub only reads them there): `ci.yml` (lint, tests, migrations on PostgreSQL, image build) and `smoke.yml` (this smoke test).
