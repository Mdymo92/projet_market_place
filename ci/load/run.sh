#!/usr/bin/env bash
# Test de charge du Saga de commande, puis les contrôles d'intégrité (docs/performance.md, section "Test de charge").
# Nécessite la stack démarrée et les utilisateurs de test (make up). À lancer depuis la racine du dépôt : bash ci/load/run.sh
# Réglages (environnement) : RATE (commandes/s, 12), READ_RATE (15), DURATION (60s), HOT_PRODUCT (42), HOT_STOCK (60),
#   ORDERS_P95_MS (1000) et READS_P95_MS (500) : budgets de latence, plus larges dans le smoke test (runner CI partagé).
# Code de sortie : 1 si un seuil k6 ou une règle d'intégrité échoue.
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; source .env; set +a
GW=http://localhost:8000
RATE=${RATE:-12}; READ_RATE=${READ_RATE:-15}; DURATION=${DURATION:-60s}
HOT=${HOT_PRODUCT:-42}; HOT_STOCK=${HOT_STOCK:-60}
PSQL="docker compose exec -T postgres psql -U $POSTGRES_USER -d market"
mkdir -p ci/load/results

# 1. le produit disputé : peu d'unités, toutes dans un seul entrepôt, pour que les acheteurs se disputent les dernières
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

# 3. laisser finir les Sagas arrêtés par un timeout (tâche de reprise) et l'outbox se vider, puis vérifier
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
