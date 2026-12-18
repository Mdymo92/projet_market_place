#!/usr/bin/env bash
# Haute disponibilité de Kafka (docs/haute-disponibilite.md, critère 10) : un broker sur les 3 est arrêté,
# les commandes continuent d'être payées et leurs événements arrivent toujours dans Kafka, puis le broker revient et rattrape.
#   1. montre les réplicas du topic orders (3 réplicas, 3 synchronisés)
#   2. arrête un broker (BROKER, par défaut kafka = broker 1, le seul que chaque client connaissait avant)
#   3. passe ORDERS commandes via Kong (5 par défaut) : chacune doit être 201 payée
#   4. vérifie que les outbox se vident pendant que le broker est arrêté (événements écrits avec acks=all sur 2 brokers)
#      et que le topic orders a reçu les nouveaux événements
#   5. redémarre le broker et attend qu'aucune partition ne soit sous-répliquée
# Nécessite la stack démarrée et les utilisateurs de test (make up). À lancer depuis la racine du dépôt : bash ci/load/kafka-failover.sh
# Windows : powershell -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1
# Code de sortie : 1 si une commande a échoué, si un événement est resté dans une outbox, ou si le broker n'a pas rattrapé.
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
# les outils Kafka tournent dans un broker qui reste démarré
TOOLS=kafka-3; [ "$BROKER" = kafka-3 ] && TOOLS=kafka-2
KT="docker compose exec -T $TOOLS /opt/kafka/bin"
log() { echo "[$(date +%T)] $*"; }
FAILED=0
fail() { log "FAIL $*"; FAILED=1; }
describe() { $KT/kafka-topics.sh --bootstrap-server "$BOOT" --describe --topic orders 2>/dev/null | grep -E "Partition:" | sed -E 's/^\s*Topic: orders\s*//' ; }
under_replicated() { $KT/kafka-topics.sh --bootstrap-server "$BOOT" --describe --under-replicated-partitions 2>/dev/null | grep -c "Partition:"; }
offsets() { $KT/kafka-get-offsets.sh --bootstrap-server "$BOOT" --topic "$1" 2>/dev/null | awk -F: '{s += $3} END {print s + 0}'; }
waiting() { $PSQL -c "SELECT (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)" | tr -d '\r '; }

# 0. les 3 brokers démarrés et synchronisés avant le test
docker compose start "${BROKERS[@]}" > /dev/null 2>&1
for _ in $(seq 60); do [ "$(under_replicated)" = 0 ] && break; sleep 2; done
log "before: topic orders, 3 brokers up"; describe
[ "$(under_replicated)" = 0 ] || { log "partitions under-replicated before the test, stop here"; exit 1; }

# 1. un broker tombe
EV0=$(offsets orders)
log "docker compose stop $BROKER"
docker compose stop "$BROKER" > /dev/null 2>&1
T0=$SECONDS
sleep 5
log "with $BROKER down (leaders moved, Isr = 2 brokers):"; describe

# 2. commandes via Kong pendant que le broker est arrêté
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

# 3. les relais outbox publient sur les 2 brokers restants (acks=all, min.insync.replicas=2)
for _ in $(seq 30); do [ "$(waiting)" = 0 ] && break; sleep 2; done
W=$(waiting)
log "events still waiting in the outboxes: $W"
[ "$W" = 0 ] || fail "$W events not published with $BROKER down"
EV=$(( $(offsets orders) - EV0 ))
log "new events in topic orders while $BROKER was down: $EV"
[ "$EV" -ge "$ORDERS" ] || fail "only $EV new events in topic orders for $ORDERS orders"

# 4. le broker revient et recopie ce qu'il a manqué
log "docker compose start $BROKER (down for $((SECONDS - T0)) s)"
docker compose start "$BROKER" > /dev/null 2>&1
T1=$SECONDS
for _ in $(seq 90); do [ "$(under_replicated)" = 0 ] && break; sleep 2; done
U=$(under_replicated)
[ "$U" = 0 ] && log "$BROKER back in sync after $((SECONDS - T1)) s" || fail "$U partitions still under-replicated $((SECONDS - T1)) s after the start"
log "after:"; describe

if [ "$FAILED" = 0 ]; then log "kafka failover: PASSED ($OK/$ORDERS orders paid, 0 event lost, $BROKER back in sync)"; else log "kafka failover: FAILED"; fi
exit "$FAILED"
