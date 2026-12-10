#!/usr/bin/env bash
# High availability test of the order service (docs/haute-disponibilite.md, criterion 10).
# Orders flow through Kong for 90 s (ci/load/failover.js) while this script:
#   t=20 s  stops orders-service cleanly (docker stop: SIGTERM, calls in progress finish)
#   t=35 s  starts it again: Kong's health checks put it back in the rotation
#   t=55 s  kills orders-service-2 (SIGKILL: a crash, Sagas in progress are cut half way)
#   t=70 s  starts it again
# then checks that no order failed, that Kong sees both instances healthy, and the 11 integrity rules
# (ci/load/integrity.sql: nothing lost, paid twice, left pending or oversold, one event per step).
# Needs the stack up and the test users (make up, make seed). Run from the repo root: bash ci/load/failover.sh
# Settings (environment): RATE (orders/s, 5), READ_RATE (2), ORDERS_P95_MS (3000, retries included).
# Exit code: 1 if an order failed, an instance did not come back, or an integrity rule fails.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; source .env; set +a
PSQL="docker compose exec -T postgres psql -U $POSTGRES_USER -d market"
ADMIN=http://localhost:8001   # Kong admin API (bound to 127.0.0.1)
HOT=42
mkdir -p ci/load/results
log() { echo "[$(date +%T)] $*"; }

# what Kong thinks of each instance: "orders-1=HEALTHY orders-2=UNHEALTHY"
# (targets are the fixed IPs of docker-compose.yml, shown here by instance name)
health() {
  curl -s "$ADMIN/upstreams/orders-upstream/health" | python3 -c '
import json, sys
names = {"10.213.200.11:8000": "orders-1", "10.213.200.12:8000": "orders-2"}
print(" ".join(sorted("%s=%s" % (names.get(t["target"], t["target"]), t["health"]) for t in json.load(sys.stdin)["data"])))' 2>&1
}
both_healthy() { [ "$(health)" = "orders-1=HEALTHY orders-2=HEALTHY" ]; }
wait_healthy() {  # $1 = max seconds
  for _ in $(seq "$1"); do both_healthy && return 0; sleep 1; done
  return 1
}

# 0. both instances running and healthy in Kong before the test
docker compose start orders-service orders-service-2 > /dev/null 2>&1
if ! wait_healthy 90; then log "instances not healthy before the test: $(health)"; exit 1; fi
log "before: $(health)"
SINCE=$($PSQL -tAc "SELECT coalesce(max(id), 0) FROM orders.orders" | tr -d '\r ')
HOT_BEFORE=$($PSQL -tAc "SELECT coalesce(sum(quantity), 0) FROM inventory.stock WHERE product_id = $HOT" | tr -d '\r ')
log "orders after id $SINCE belong to the test"

# 1. traffic through Kong in the background, failures on a timeline
T0=$SECONDS
at() { while ((SECONDS - T0 < $1)); do sleep 1; done; }
docker compose --profile load run --rm -e RATE="${RATE:-5}" -e READ_RATE="${READ_RATE:-2}" -e DURATION=90s \
  -e ORDERS_P95_MS="${ORDERS_P95_MS:-3000}" k6 run --quiet /scripts/failover.js > ci/load/results/failover-k6.txt 2>&1 &
K6_PID=$!

at 20; log "t=$((SECONDS - T0)) s: docker compose stop orders-service (clean stop)"
docker compose stop orders-service > /dev/null 2>&1
at 26; log "t=$((SECONDS - T0)) s: Kong sees $(health)"
at 35; log "t=$((SECONDS - T0)) s: docker compose start orders-service"
docker compose start orders-service > /dev/null 2>&1
# killing the other one while this one is still out would leave no instance: that is not failover, stop there
RETURNED=1
if wait_healthy 18; then RETURNED=0; log "t=$((SECONDS - T0)) s: back in the rotation: $(health)"
else log "t=$((SECONDS - T0)) s: FAIL orders-1 not back in the rotation 18 s after its start: $(health); orders-2 is not killed"; fi
if [ "$RETURNED" = 0 ]; then
  at 55; log "t=$((SECONDS - T0)) s: docker compose kill orders-service-2 (crash, SIGKILL)"
  docker compose kill orders-service-2 > /dev/null 2>&1
  at 61; log "t=$((SECONDS - T0)) s: Kong sees $(health)"
  at 70; log "t=$((SECONDS - T0)) s: docker compose start orders-service-2"
  docker compose start orders-service-2 > /dev/null 2>&1
fi

wait $K6_PID; K6=$?
grep -v 'level=warn' ci/load/results/failover-k6.txt
echo "client retries (time, call, what the gateway answered):"
grep 'level=warn' ci/load/results/failover-k6.txt | sed -E 's/.*time="[^T]*T([0-9:]+)[^"]*".*msg="([^"]*)".*/  \1 \2/' | head -40
echo "k6 exit code: $K6 (0 = every order answered, both instances used)"

# 2. both instances back and healthy in Kong
if wait_healthy 60; then BACK=0; log "after: $(health)"; else BACK=1; log "an instance did not come back: $(health)"; fi

# 3. Sagas cut by the crash end (retry or recovery task), outbox empties, then the integrity rules
for _ in $(seq 40); do
  LEFT=$($PSQL -tAc "SELECT (SELECT count(*) FROM orders.orders WHERE id > $SINCE AND status = 'pending')
    + (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL)
    + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)" | tr -d '\r ')
  [ "$LEFT" = 0 ] && break
  sleep 3
done
OUT=$($PSQL -v since="$SINCE" -v hot="$HOT" -v hot_initial="$HOT_BEFORE" -f - < ci/load/integrity.sql 2>&1)
echo "$OUT"
BAD=$(echo "$OUT" | awk -F'|' '/^ [0-9][0-9]\./ { s += $2 } END { print s + 0 }')
echo "integrity: $BAD violations"
[ "$K6" = 0 ] && [ "$RETURNED" = 0 ] && [ "$BACK" = 0 ] && [ "$BAD" = 0 ]
