#!/usr/bin/env bash
# Lance toutes les suites de tests : chaque service séparément (chacun a son propre paquet `app`), puis les contrôles transverses.
set -euo pipefail
cd "$(dirname "$0")/.."
status=0
for dir in services/*-service data/dashboard-api; do
  echo "=== $dir"
  (cd "$dir" && python -m pytest -q -p no:cacheprovider) || status=1
done
echo "=== data/spark/tests (Spark transforms; skipped without pyspark, run in CI)"
python -m pytest -q -p no:cacheprovider data/spark/tests || status=1
echo "=== ci/tests (cross-service checks)"
python -m pytest -q -p no:cacheprovider ci/tests || status=1
exit $status
