#!/usr/bin/env bash
# High availability of Kafka (docs/haute-disponibilite.md, criterion 10): one broker of the 3 is stopped,
# orders keep being paid and their events still reach Kafka, then the broker comes back and catches up.
#   1. shows the replicas of topic orders (3 replicas, 3 in sync)
#   2. stops one broker (BROKER, default kafka = broker 1, the one every client used to know alone)
#   3. places ORDERS orders through Kong (default 5): each must be 201 paid
#   4. checks that the outboxes empty while the broker is down (events written with acks=all on 2 brokers)
#      and that the orders topic got the new events
#   5. starts the broker again and waits until no partition is under-replicated
# Needs the stack up and the test users (make up). Run from the repo root: bash ci/load/kafka-failover.sh
# Windows: powershell -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1
# Exit code: 1 if an order failed, an event stayed in an outbox, or the broker did not catch up.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; source .env; set +a
BROKER="${BROKER:-kafka}"
ORDERS="${ORDERS:-5}"
GW=http://localhost:8000
PSQL="docker compose exec -T postgres psql -U $POSTGRES_USER -d market -tA"
BROKERS=(kafka kafka-2 kafka-3)
BOOT=kafka:9092,kafka-2:9092,kafka-3:9092
case " ${BROKERS[*]} " in *" $BROKER "*) ;; *) echo "BROKER must be one of: ${BROKERS[*]}"; exit 2 ;; esac
# Kafka tools run in a broker that stays up
TOOLS=kafka-3; [ "$BROKER" = kafka-3 ] && TOOLS=kafka-2
KT="docker compose exec -T $TOOLS /opt/kafka/bin"
log() { echo "[$(date +%T)] $*"; }
FAILED=0
fail() { log "FAIL $*"; FAILED=1; }
describe() { $KT/kafka-topics.sh --bootstrap-server "$BOOT" --describe --topic orders 2>/dev/null | grep -E "Partition:" | sed -E 's/^\s*Topic: orders\s*//' ; }
under_replicated() { $KT/kafka-topics.sh --bootstrap-server "$BOOT" --describe --under-replicated-partitions 2>/dev/null | grep -c "Partition:"; }
offsets() { $KT/kafka-get-offsets.sh --bootstrap-server "$BOOT" --topic "$1" 2>/dev/null | awk -F: '{s += $3} END {print s + 0}'; }
waiting() { $PSQL -c "SELECT (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)" | tr -d '\r '; }

# 0. the 3 brokers up and in sync before the test
docker compose start "${BROKERS[@]}" > /dev/null 2>&1
for _ in $(seq 60); do [ "$(under_replicated)" = 0 ] && break; sleep 2; done
log "before: topic orders, 3 brokers up"; describe
[ "$(under_replicated)" = 0 ] || { log "partitions under-replicated before the test, stop here"; exit 1; }

# 1. one broker down
EV0=$(offsets orders)
log "docker compose stop $BROKER"
docker compose stop "$BROKER" > /dev/null 2>&1
T0=$SECONDS
sleep 5
log "with $BROKER down (leaders moved, Isr = 2 brokers):"; describe

# 2. orders through Kong while the broker is down
TOKEN=$(curl -s --max-time 15 -H 'Content-Type: application/json' \
  --data "{\"email\":\"admin@market.local\",\"password\":\"$SEED_ADMIN_PASSWORD\"}" "$GW/v1/auth/login" |
  python3 -c 'import json,sys;print(json.load(sys.stdin).get("access_token",""))' 2>/dev/null)
[ -n "$TOKEN" ] || fail "admin login"
RUN=$(date +%s)
OK=0
for i in $(seq "$ORDERS"); do
  ANSWER=$(curl -s --max-time 20 -w ' %{http_code}' -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: kafka-failover-$RUN-$i" \
    -H 'Content-Type: application/json' --data "{\"customer_id\":7,\"items\":[{\"product_id\":$((20 + i)),\"quantity\":1}]}" "$GW/v1/orders")
  STATUS=$(echo "${ANSWER% *}" | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d.get("id"), d.get("status"))' 2>/dev/null)
  log "order $i -> ${ANSWER##* } $STATUS"
  [ "${ANSWER##* }" = 201 ] && [ "${STATUS##* }" = paid ] && OK=$((OK + 1))
done
[ "$OK" = "$ORDERS" ] || fail "$((ORDERS - OK)) of $ORDERS orders not paid while $BROKER was down"

# 3. the outbox relays publish to the 2 brokers left (acks=all, min.insync.replicas=2)
for _ in $(seq 30); do [ "$(waiting)" = 0 ] && break; sleep 2; done
W=$(waiting)
log "events still waiting in the outboxes: $W"
[ "$W" = 0 ] || fail "$W events not published with $BROKER down"
EV=$(( $(offsets orders) - EV0 ))
log "new events in topic orders while $BROKER was down: $EV"
[ "$EV" -ge "$ORDERS" ] || fail "only $EV new events in topic orders for $ORDERS orders"

# 4. the broker comes back and copies what it missed
log "docker compose start $BROKER (down for $((SECONDS - T0)) s)"
docker compose start "$BROKER" > /dev/null 2>&1
T1=$SECONDS
for _ in $(seq 90); do [ "$(under_replicated)" = 0 ] && break; sleep 2; done
U=$(under_replicated)
[ "$U" = 0 ] && log "$BROKER back in sync after $((SECONDS - T1)) s" || fail "$U partitions still under-replicated $((SECONDS - T1)) s after the start"
log "after:"; describe

if [ "$FAILED" = 0 ]; then log "kafka failover: PASSED ($OK/$ORDERS orders paid, 0 event lost, $BROKER back in sync)"; else log "kafka failover: FAILED"; fi
exit "$FAILED"
