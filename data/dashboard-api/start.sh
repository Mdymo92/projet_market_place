#!/bin/sh
# Container start: migrate our schema, load demo data if empty, then serve.
set -e
if [ -f alembic.ini ]; then alembic upgrade head; fi
if [ -f app/seed.py ]; then python -m app.seed; fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
