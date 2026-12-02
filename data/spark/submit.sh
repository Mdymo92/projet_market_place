#!/bin/sh
# Run one batch job of data/spark/jobs in the spark-batch container:
#   sh /app/spark/submit.sh <job name> [job arguments]
# e.g. sh /app/spark/submit.sh raw_to_staging --since 2026-12-01
set -e
job="$1"
shift
exec /opt/spark/bin/spark-submit --properties-file /app/spark/spark-defaults.conf \
  --conf spark.ui.enabled=false "/app/spark/jobs/${job}.py" "$@"
