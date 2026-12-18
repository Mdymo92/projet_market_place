#!/bin/sh
# Lance un job batch de data/spark/jobs dans le conteneur spark-batch :
#   sh /app/spark/submit.sh <nom du job> [arguments du job]
# par exemple sh /app/spark/submit.sh raw_to_staging --since 2026-12-01
set -e
job="$1"
shift
exec /opt/spark/bin/spark-submit --properties-file /app/spark/spark-defaults.conf \
  --conf spark.ui.enabled=false "/app/spark/jobs/${job}.py" "$@"
