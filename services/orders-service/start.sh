#!/bin/sh
# Container start: migrate our schema, load demo data if empty, then serve.
set -e
if [ -f alembic.ini ]; then alembic upgrade head; fi
if [ -f app/seed.py ]; then python -m app.seed; fi
# on docker stop (SIGTERM): stop accepting, finish the calls in progress (at most 8 s, before Docker's
# SIGKILL at 10 s), then exit; Kong sends the next calls to the other instance
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8
