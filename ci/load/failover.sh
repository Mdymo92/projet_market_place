#!/usr/bin/env bash
# Test de haute disponibilité du service commandes (docs/haute-disponibilite.md, critère 10).
# Les commandes passent par Kong pendant 90 s (ci/load/failover.js) pendant que ce script :
#   t=20 s  arrête proprement orders-service (docker stop : SIGTERM, les appels en cours se terminent)
#   t=35 s  le redémarre : les health checks de Kong le remettent dans la rotation
#   t=55 s  tue orders-service-2 (SIGKILL : un crash, les Sagas en cours sont coupés à mi-chemin)
#   t=70 s  le redémarre
# puis vérifie qu'aucune commande n'a échoué, que Kong voit les deux instances saines, et les 11 règles d'intégrité
# (ci/load/integrity.sql : rien de perdu, payé deux fois, laissé en pending ou survendu, un événement par étape).
# Nécessite la stack démarrée et les utilisateurs de test (make up). À lancer depuis la racine du dépôt : bash ci/load/failover.sh
# Réglages (environnement) : RATE (commandes/s, 5), READ_RATE (2), ORDERS_P95_MS (3000, nouvelles tentatives comprises).
# Code de sortie : 1 si une commande a échoué, si une instance n'est pas revenue, ou si une règle d'intégrité échoue.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; source .env; set +a
PSQL="docker compose exec -T postgres psql -U $POSTGRES_USER -d market"
ADMIN=http://localhost:8001   # API admin de Kong (liée à 127.0.0.1)
HOT=42
mkdir -p ci/load/results
log() { echo "[$(date +%T)] $*"; }

# ce que Kong pense de chaque instance : "orders-1=HEALTHY orders-2=UNHEALTHY"
# (les cibles sont les IP fixes de docker-compose.yml, montrées ici par nom d'instance)
health() {
  curl -s "$ADMIN/upstreams/orders-upstream/health" | python3 -c '
import json, sys
names = {"10.213.200.11:8000": "orders-1", "10.213.200.12:8000": "orders-2"}
print(" ".join(sorted("%s=%s" % (names.get(t["target"], t["target"]), t["health"]) for t in json.load(sys.stdin)["data"])))' 2>&1
}
both_healthy() { [ "$(health)" = "orders-1=HEALTHY orders-2=HEALTHY" ]; }
wait_healthy() {  # $1 = secondes max
  for _ in $(seq "$1"); do both_healthy && return 0; sleep 1; done
  return 1
}

# 0. les deux instances tournent et sont saines dans Kong avant le test
docker compose start orders-service orders-service-2 > /dev/null 2>&1
if ! wait_healthy 90; then log "instances not healthy before the test: $(health)"; exit 1; fi
log "before: $(health)"
SINCE=$($PSQL -tAc "SELECT coalesce(max(id), 0) FROM orders.orders" | tr -d '\r ')
HOT_BEFORE=$($PSQL -tAc "SELECT coalesce(sum(quantity), 0) FROM inventory.stock WHERE product_id = $HOT" | tr -d '\r ')
log "orders after id $SINCE belong to the test"

# 1. trafic via Kong en arrière-plan, pannes selon un calendrier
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
# tuer l'autre pendant que celle-ci est encore arrêtée ne laisserait aucune instance : ce n'est plus un failover, on s'arrête là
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

# 2. les deux instances revenues et saines dans Kong
if wait_healthy 60; then BACK=0; log "after: $(health)"; else BACK=1; log "an instance did not come back: $(health)"; fi

# 3. les Sagas coupés par le crash se terminent (nouvelle tentative ou tâche de reprise), l'outbox se vide, puis les règles d'intégrité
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
