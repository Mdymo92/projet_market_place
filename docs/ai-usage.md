# AI usage log

Kept for the dossier: what was generated with an AI assistant, and what we checked or changed.

| Date | Part | Generated | Checked / changed by us |
| --- | --- | --- | --- |
| 2026-11-30 | Catalog seed | `scripts/import_mice.py`: spreadsheet to Mongo JSON, PostgreSQL seed, generator prices | Checked on PostgreSQL 16: 198 products, fill rates 62/78/93 %, totals match order lines; consistency tests added |
| 2026-11-13 | Whole repo | Initial scaffold: compose, configs, SQL, contracts, auth service, common lib, tests, CI | SQL scripts run on PostgreSQL 16; unit tests pass; to review together before merge |
