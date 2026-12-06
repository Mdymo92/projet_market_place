#!/usr/bin/env bash
# Load test of the order Saga, then the integrity checks (docs/performance.md, section "Test de charge").
# Needs the stack up and the test users (make up, make seed). Run from the repo root: bash ci/load/run.sh
# Settings (environment): RATE (orders/s, 12), READ_RATE (15), DURATION (60s), HOT_PRODUCT (42), HOT_STOCK (60),
#   ORDERS_P95_MS (1000) and READS_P95_MS (500): latency budgets, wider in the smoke test (shared CI runner).
# Exit code: 1 if a k6 threshold or an integrity rule fails.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; source .env; set +a
GW=http://localhost:8000
RATE=${RATE:-12}; READ_RATE=${READ_RATE:-15}; DURATION=${DURATION:-60s}
HOT=${HOT_PRODUCT:-42}; HOT_STOCK=${HOT_STOCK:-60}
PSQL="docker compose exec -T postgres psql -U $POSTGRES_USER -d market"
mkdir -p ci/load/results

# 1. the hot product: few units, all in one warehouse, so buyers compete for the last ones
TOKEN=$(curl -s -H 'Content-Type: application/json' -d "{\"email\":\"logistics@market.local\",\"password\":\"$SEED_LOGISTICS_PASSWORD\"}" \
  $GW/v1/auth/login | python3 -c 'import json,sys;print(json.load(sys.stdin)["access_token"])')
for w in 1 2 3; do
  q=$([ $w = 1 ] && echo "$HOT_STOCK" || echo 0)
  curl -s -o /dev/null -w "stock of product $HOT in warehouse $w set to $q: %{http_code}\n" -X PUT \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d "{\"warehouse_id\":$w,\"quantity\":$q}" \
    "$GW/v1/inventory/$HOT"
done
SINCE=$($PSQL -tAc "SELECT coalesce(max(id), 0) FROM orders.orders" | tr -d '\r ')
echo "orders after id $SINCE belong to the test; $RATE orders/s and $READ_RATE reads/s for $DURATION"

# 2. k6
docker compose --profile load run --rm -e RATE="$RATE" -e READ_RATE="$READ_RATE" -e DURATION="$DURATION" \
  -e HOT_PRODUCT="$HOT" -e ORDERS_P95_MS="${ORDERS_P95_MS:-1000}" -e READS_P95_MS="${READS_P95_MS:-500}" k6 run --quiet /scripts/orders.js
K6=$?
echo "k6 exit code: $K6 (0 = every threshold met)"

# 3. let the Sagas stopped by a timeout end (recovery task) and the outbox empty, then check
for _ in $(seq 40); do
  LEFT=$($PSQL -tAc "SELECT (SELECT count(*) FROM orders.orders WHERE id > $SINCE AND status = 'pending')
    + (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL)
    + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)" | tr -d '\r ')
  [ "$LEFT" = 0 ] && break
  sleep 3
done
OUT=$($PSQL -v since="$SINCE" -v hot="$HOT" -v hot_initial="$HOT_STOCK" -f - < ci/load/integrity.sql 2>&1)
echo "$OUT"
BAD=$(echo "$OUT" | awk -F'|' '/^ [0-9][0-9]\./ { s += $2 } END { print s + 0 }')
echo "integrity: $BAD violations"
[ "$K6" = 0 ] && [ "$BAD" = 0 ]
