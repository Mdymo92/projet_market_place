#!/usr/bin/env bash
# Smoke test de toute la plateforme sur un hôte Docker neuf (Linux, macOS, GitHub Actions).
# Mêmes contrôles que ci/smoke-test.ps1 (Windows). À lancer depuis la racine du dépôt :  bash ci/smoke-test.sh  (ou make smoke)
# Écrit smoke-report.txt avec chaque contrôle et les logs des conteneurs en échec ; sort en 1 si un contrôle échoue.
set -uo pipefail
cd "$(dirname "$0")/.."

REPORT=smoke-report.txt
echo "Market smoke test - $(date -Iseconds)" > "$REPORT"
PASS=0; FAIL=0; FAILED=(); JOB_S=()
GW=http://localhost:8000
DC="docker compose --profile data --profile obs"

log() { echo "$*" | tee -a "$REPORT"; }
run() { log ""; log "### $1"; shift; "$@" >> "$REPORT" 2>&1; }
check() { # nom obtenu attendu
  if [ "$2" == "$3" ]; then PASS=$((PASS + 1)); log "OK   $1  (expected $3, got $2)"
  else FAIL=$((FAIL + 1)); FAILED+=("$1"); log "FAIL $1  (expected $3, got $2)"; fi
}
code() { # méthode url [en-tête...] [-- corps]
  local m=$1 u=$2; shift 2; local args=()
  while [ $# -gt 0 ] && [ "$1" != "--" ]; do args+=(-H "$1"); shift; done
  [ "${1:-}" == "--" ] && args+=(-H "Content-Type: application/json" --data "$2")
  curl -s -o /tmp/smoke_body -w '%{http_code}' -X "$m" "${args[@]}" --max-time 15 "$u"
}
wait_for() { # nom secondes commande...
  local name=$1 limit=$2; shift 2; local t0=$SECONDS
  while [ $((SECONDS - t0)) -lt "$limit" ]; do
    if "$@" >/dev/null 2>&1; then log "ready: $name after $((SECONDS - t0)) s"; return 0; fi
    sleep 5
  done
  log "TIMEOUT waiting for $name ($limit s)"; return 1
}

# ---------------------------------------------------------------- préparation
[ -f .env ] || { cp .env.example .env; log ".env created from .env.example"; }
set -a; source .env; set +a
run "docker version" docker version --format '{{.Server.Version}}'
run "git" git log --oneline -1

# ---------------------------------------------------------------- 1. socle
run "1. core: build and start (databases, Kafka, Kong, services)" docker compose up -d --build
wait_for "Kong" 300 bash -c "[ \$(curl -s -o /dev/null -w '%{http_code}' $GW/v1/orders) == 401 ]"
wait_for "auth service" 180 bash -c "[ \$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{\"email\":\"x@x.x\",\"password\":\"wrong-password\"}' $GW/v1/auth/login) == 401 ]"
run "seed users" docker compose exec -T auth-service python -m app.seed_users

log ""; log "### Security checks (volet 3)"
check "GET /v1/orders without token -> 401 (Kong)" "$(code GET $GW/v1/orders)" 401
check "login with wrong password -> 401" "$(code POST $GW/v1/auth/login -- '{"email":"analyst@market.local","password":"wrong-password"}')" 401
check "login analyst -> 200" "$(code POST $GW/v1/auth/login -- "{\"email\":\"analyst@market.local\",\"password\":\"$SEED_ANALYST_PASSWORD\"}")" 200
A="Authorization: Bearer $(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("access_token",""))' 2>/dev/null)"
code POST $GW/v1/auth/login -- "{\"email\":\"admin@market.local\",\"password\":\"$SEED_ADMIN_PASSWORD\"}" > /dev/null
ADM="Authorization: Bearer $(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("access_token",""))' 2>/dev/null)"
EXPIRED="Authorization: Bearer $(python3 - <<EOF
import base64, hashlib, hmac, json, time
b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=")
h, p = b({"alg": "HS256", "typ": "JWT"}), b({"sub": "1", "roles": ["admin"], "iss": "$JWT_ISSUER", "exp": int(time.time()) - 60})
s = base64.urlsafe_b64encode(hmac.new(b"$JWT_SECRET", h + b"." + p, hashlib.sha256).digest()).rstrip(b"=")
print((h + b"." + p + b"." + s).decode())
EOF
)"
check "GET /v1/orders with expired token -> 401 (Kong)" "$(code GET $GW/v1/orders "$EXPIRED")" 401
check "GET /v1/auth/me as analyst -> 200" "$(code GET $GW/v1/auth/me "$A")" 200
check "POST /v1/orders as analyst -> 403" "$(code POST $GW/v1/orders "$A" "Idempotency-Key: smoke-0001" -- '{"customer_id":1,"items":[{"product_id":1,"quantity":1}]}')" 403
check "GET /v1/admin/users as analyst -> 403" "$(code GET $GW/v1/admin/users "$A")" 403
check "GET /v1/admin/users as admin -> 200" "$(code GET $GW/v1/admin/users "$ADM")" 200
check "GET /v1/orders as analyst -> 200 (all orders)" "$(code GET $GW/v1/orders "$A")" 200
OTHER=$(python3 -c 'import json;print(next(o["id"] for o in json.load(open("/tmp/smoke_body")) if o["customer_id"] != 36))' 2>/dev/null)

log ""; log "### Stock service (SQLAlchemy + Alembic)"
code POST $GW/v1/auth/login -- "{\"email\":\"logistics@market.local\",\"password\":\"$SEED_LOGISTICS_PASSWORD\"}" > /dev/null
LOG="Authorization: Bearer $(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("access_token",""))' 2>/dev/null)"
check "GET /v1/warehouses as logistics -> 200" "$(code GET $GW/v1/warehouses "$LOG")" 200
cat /tmp/smoke_body >> "$REPORT"; echo >> "$REPORT"
check "warehouses near saturation (fill > 90%)" "$(python3 -c 'import json;print(",".join(w["name"] for w in json.load(open("/tmp/smoke_body")) if w["status"]=="near_saturation"))' 2>/dev/null)" "Marseille Vitrolles"
check "PUT /v1/inventory/1 as analyst -> 403 (stock:write)" "$(code PUT $GW/v1/inventory/1 "$A" -- '{"warehouse_id":1,"quantity":5}')" 403

log ""; log "### Catalog (GraphQL + MongoDB)"
check "GraphQL products query -> 200" "$(code POST $GW/graphql "$A" -- '{"query":"{ products(limit: 3) { total items { productId name priceCents category } } categories }"}')" 200
cat /tmp/smoke_body >> "$REPORT"; echo >> "$REPORT"
check "catalog has 198 mice" "$(python3 -c 'import json;print(json.load(open("/tmp/smoke_body"))["data"]["products"]["total"])' 2>/dev/null)" 198
code POST $GW/graphql "$A" -- '{"query":"mutation { archiveProduct(productId: 1) { productId } }"}' > /dev/null
check "GraphQL mutation as analyst is refused (FORBIDDEN)" "$(grep -qi forbidden /tmp/smoke_body && echo true || echo false)" true

log ""; log "### Customers (teacher's note: browse without account, log in to order)"
check "GraphQL catalog without token -> 200 (public)" "$(code POST $GW/graphql -- '{"query":"{ products(limit: 1) { total } }"}')" 200
check "visitor sees the 198 active mice" "$(python3 -c 'import json;print(json.load(open("/tmp/smoke_body"))["data"]["products"]["total"])' 2>/dev/null)" 198
code POST $GW/graphql -- '{"query":"mutation { archiveProduct(productId: 1) { productId } }"}' > /dev/null
check "GraphQL mutation without token is refused (FORBIDDEN)" "$(grep -qi forbidden /tmp/smoke_body && echo true || echo false)" true
check "GraphQL with an expired token -> 401 (catalog service)" "$(code POST $GW/graphql "$EXPIRED" -- '{"query":"{ categories }"}')" 401
NEWMAIL="smoke-$(date +%s)@example.com"
check "customer sign-up -> 201" "$(code POST $GW/v1/auth/register -- "{\"email\":\"$NEWMAIL\",\"password\":\"smoke-password-123\",\"name\":\"Smoke\"}")" 201
NEW="Authorization: Bearer $(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("access_token",""))' 2>/dev/null)"
check "same email again -> 409" "$(code POST $GW/v1/auth/register -- "{\"email\":\"$NEWMAIL\",\"password\":\"smoke-password-123\",\"name\":\"Smoke\"}")" 409
check "GET /v1/orders as the new customer -> 200" "$(code GET $GW/v1/orders "$NEW")" 200
check "new customer has no orders yet" "$(python3 -c 'import json;print(len(json.load(open("/tmp/smoke_body"))))' 2>/dev/null)" 0
# le compte de test est supprimé à nouveau, pour que l'onglet 6 "Accès & rôles" ne se remplisse pas de smoke-...@example.com
code GET $GW/v1/auth/me "$NEW" > /dev/null
NEWID=$(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("id",""))' 2>/dev/null)
check "admin deletes the test customer -> 204" "$(code DELETE "$GW/v1/admin/users/$NEWID" "$ADM")" 204
check "deleted customer can no longer log in -> 401" "$(code POST $GW/v1/auth/login -- "{\"email\":\"$NEWMAIL\",\"password\":\"smoke-password-123\"}")" 401
check "login customer client36 -> 200" "$(code POST $GW/v1/auth/login -- "{\"email\":\"client36@example.com\",\"password\":\"$SEED_CUSTOMER_PASSWORD\"}")" 200
CUS="Authorization: Bearer $(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("access_token",""))' 2>/dev/null)"
check "GET /v1/orders as customer -> 200" "$(code GET $GW/v1/orders?customer_id=1 "$CUS")" 200
check "customer only gets their own 3 orders" "$(python3 -c 'import json;o=json.load(open("/tmp/smoke_body"));print(len(o), sorted({x["customer_id"] for x in o}))' 2>/dev/null)" "3 [36]"
check "GET another customer's order as customer -> 403" "$(code GET $GW/v1/orders/$OTHER "$CUS")" 403
check "POST /v1/orders for another customer -> 403" "$(code POST $GW/v1/orders "$CUS" "Idempotency-Key: smoke-0002" -- '{"customer_id":1,"items":[{"product_id":1,"quantity":1}]}')" 403
check "GET /v1/warehouses as customer -> 403" "$(code GET $GW/v1/warehouses "$CUS")" 403
check "GET /v1/dashboard/summary as customer -> 403" "$(code GET $GW/v1/dashboard/summary "$CUS")" 403

log ""; log "### Databases (volet 1)"
run "warehouse fill rates" docker compose exec -T postgres psql -U "$POSTGRES_USER" -d market -c \
  "SELECT w.name, round(100.0*sum(s.quantity)/w.capacity_units,1) AS fill_pct FROM inventory.warehouses w JOIN inventory.stock s ON s.warehouse_id=w.id GROUP BY w.id ORDER BY w.id;"
ISO=$(docker compose exec -T -e PGPASSWORD="$ORDERS_DB_PASSWORD" postgres psql -h localhost -U orders_svc -d market -c 'SELECT 1 FROM inventory.stock LIMIT 1;' 2>&1)
echo "$ISO" >> "$REPORT"
check "orders_svc cannot read inventory" "$(grep -q 'permission denied' <<<"$ISO" && echo true || echo false)" true
MC=$(docker compose exec -T mongo mongosh --quiet -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --authenticationDatabase admin \
  --eval 'db.getSiblingDB("market").catalog.countDocuments()' 2>&1 | tail -1 | tr -d '\r ')
check "mongo has 198 products" "$MC" 198
MONGO="docker compose exec -T mongo mongosh --quiet -u $MONGO_ROOT_USER -p $MONGO_ROOT_PASSWORD --authenticationDatabase admin market --eval"
check "mongo product_id counter at 198" "$($MONGO 'db.counters.findOne({_id: "product_id"}).seq' 2>&1 | tail -1 | tr -d '\r ')" 198
check "mongo catalog indexes" "$($MONGO 'db.catalog.getIndexes().map(i => i.name + (i.unique ? "(unique)" : "")).sort().join(",")' 2>&1 | tail -1 | tr -d '\r ')" \
  "_id_,category_1,name_text_description_text,product_id_1(unique)"
check "mongo validator rejects a product without price" "$($MONGO 'try { db.catalog.insertOne({product_id: NumberInt(9999), name: "x", category: "x", status: "active"}); "accepted" } catch (e) { e.code === 121 ? "rejected" : e.message }' 2>&1 | tail -1 | tr -d '\r ')" rejected
check "mongo refuses a duplicate product_id" "$($MONGO 'try { db.catalog.insertOne({product_id: NumberInt(1), name: "x", category: "x", price_cents: NumberInt(1), status: "active"}); "accepted" } catch (e) { e.code === 11000 ? "rejected" : e.message }' 2>&1 | tail -1 | tr -d '\r ')" rejected
run "kafka topics" docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list

# ---------------------------------------------------------------- 2. data
run "2. data profile: MinIO, Spark streaming, generator" docker compose --profile data up -d --build
LAKE_LS="docker compose --profile data run --rm --no-deps minio-init ls raw"
wait_for "Spark writes the raw zone" 420 bash -c "$LAKE_LS 2>/dev/null | grep -q _delta_log"
run "minio-init" docker compose --profile data logs --tail 5 minio-init
run "generator" docker compose --profile data logs --tail 5 generator
run "spark-streaming" docker compose --profile data logs --tail 25 spark-streaming
OFF=$(docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic clicks 2>&1)
echo "$OFF" >> "$REPORT"
check "generator is producing to Kafka" "$(grep -Eq 'clicks:[0-9]+:[1-9]' <<<"$OFF" && echo true || echo false)" true
RAW=$($LAKE_LS 2>&1)
echo "$RAW" | head -8 >> "$REPORT"
check "Spark wrote Delta files in raw" "$(grep -q _delta_log <<<"$RAW" && echo true || echo false)" true

log ""; log "### Data quality: bad messages sent to Kafka on purpose (docs/qualite-donnees.md)"
# 3 messages qui cassent le contrat des expéditions, et un vrai message livré deux fois (Kafka est at least once) :
# raw_to_staging doit mettre les 3 en quarantaine avec leurs raisons et retirer la copie, sans perdre de ligne
KT="docker compose exec -T kafka /opt/kafka/bin"
NOW_ISO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
REAL=$($KT/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic shipments --from-beginning --max-messages 1 --timeout-ms 30000 2>/dev/null | head -1)
printf '%s\n' \
  '{"event_id": "smoke-broken-json", "event_type": ' \
  "{\"event_id\": \"$(python3 -c 'import uuid;print(uuid.uuid4())')\", \"event_type\": \"shipment_lost\", \"occurred_at\": \"$NOW_ISO\", \"producer\": \"smoke-test\", \"payload\": {\"shipment_id\": \"smoke-1\", \"order_id\": 1, \"warehouse_id\": 1, \"units\": 0}}" \
  "{\"event_id\": \"$(python3 -c 'import uuid;print(uuid.uuid4())')\", \"event_type\": \"shipment_shipped\", \"occurred_at\": \"$NOW_ISO\", \"producer\": \"smoke-test\", \"payload\": {\"shipment_id\": \"smoke-2\", \"order_id\": 1, \"units\": 2}}" \
  "$REAL" | $KT/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic shipments >> "$REPORT" 2>&1
check "a real shipment message read back to send it twice" "$(grep -q '"event_id"' <<<"$REAL" && echo true || echo false)" true

log ""; log "### Lake batch: PostgreSQL -> raw (make lake-extract, role analytics_reader)"
T=$SECONDS; BATCH=$(docker compose --profile data --profile batch run --rm spark-batch 2>&1); JOB_S+=("batch_postgres_to_raw $((SECONDS - T))")
echo "$BATCH" | grep -E "extracted|failed|tables extracted|Error" >> "$REPORT"
check "batch job extracted every table" "$(echo "$BATCH" | grep -oE '[0-9]+/[0-9]+ tables extracted')" "8/8 tables extracted"
check "raw has the 60 orders" "$(echo "$BATCH" | grep -oE 'extracted orders.orders: [0-9]+ rows' | grep -oE '[0-9]+ rows')" "60 rows"
check "raw has the 594 stock lines" "$(echo "$BATCH" | grep -oE 'extracted inventory.stock: [0-9]+ rows' | grep -oE '[0-9]+ rows')" "594 rows"
RAWPG=$($LAKE_LS 2>&1 | grep '^postgres/')
check "raw/postgres holds Delta tables (orders, stock, runs log)" "$(for t in orders/orders inventory/stock _runs; do grep -q "^postgres/$t/_delta_log/" <<<"$RAWPG" || echo "missing $t"; done; echo done)" done

log ""; log "### Lake batch: MongoDB catalog -> raw (make lake-extract-catalog, user analytics_reader)"
T=$SECONDS; MBATCH=$(docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw 2>&1); JOB_S+=("batch_mongo_to_raw $((SECONDS - T))")
echo "$MBATCH" | grep -E "extracted|failed|Error|Exception" >> "$REPORT"
check "catalog extract finished" "$(echo "$MBATCH" | grep -oE '[0-9]+/[0-9]+ collections extracted')" "1/1 collections extracted"
check "raw has the 198 catalog documents" "$(echo "$MBATCH" | grep -oE 'extracted mongo market.catalog: [0-9]+ documents' | grep -oE '[0-9]+ documents')" "198 documents"
check "analytics_reader cannot write to MongoDB" "$(docker compose exec -T mongo mongosh --quiet -u analytics_reader -p "$ANALYTICS_DB_PASSWORD" --authenticationDatabase market market --eval 'try { db.catalog.insertOne({product_id: NumberInt(9998)}); "accepted" } catch (e) { e.code === 13 ? "refused" : e.message }' 2>&1 | tail -1 | tr -d '\r ')" refused

log ""; log "### Lake staging: raw -> staging + quarantine (make lake-staging)"
T=$SECONDS; STAGE=$(docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging 2>&1); JOB_S+=("raw_to_staging $((SECONDS - T))")
echo "$STAGE" | grep -E "^staged|^skipped|datasets staged|Error|Exception" >> "$REPORT"
staged() { echo "$STAGE" | grep -oE "^staged $1: read [0-9]+, valid [0-9]+, quarantined [0-9]+" | sed 's/^[^:]*: //'; }  # les noms contiennent "/" : pas de sed sur $1
check "staging job finished (6 topics + 8 tables + catalog)" "$(echo "$STAGE" | grep -oE '[0-9]+ datasets staged' )" "15 datasets staged"
check "198 catalog products staged, none quarantined" "$(staged mongo/catalog)" "read 198, valid 198, quarantined 0"
check "60 orders staged, none quarantined" "$(staged postgres/orders/orders)" "read 60, valid 60, quarantined 0"
check "594 stock lines staged" "$(staged postgres/inventory/stock)" "read 594, valid 594, quarantined 0"
check "50 customers staged (email hashed)" "$(staged postgres/orders/customers)" "read 50, valid 50, quarantined 0"
check "generator clicks pass every contract check" "$(staged events/clicks | grep -oE 'quarantined [0-9]+')" "quarantined 0"
check "the 3 bad shipments in quarantine, the copy dropped" "$(echo "$STAGE" | grep -oE '^staged events/shipments: .*' | grep -oE 'quarantined [0-9]+, duplicates [0-9]+')" "quarantined 3, duplicates 1"
check "clicks staged" "$(staged events/clicks | grep -E 'valid [1-9]' >/dev/null && echo true || echo false)" true
STG=$(docker compose --profile data run --rm --no-deps minio-init ls staging 2>&1)
check "staging holds Delta tables (clicks, customers, runs log)" "$(for t in events/clicks postgres/orders/customers _runs; do grep -q "^$t/_delta_log/" <<<"$STG" || echo "missing $t"; done; echo done)" done

log ""; log "### Lake curated and consumption (make lake-curated, make lake-consumption)"
T=$SECONDS; CUR=$(docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh staging_to_curated 2>&1); JOB_S+=("staging_to_curated $((SECONDS - T))")
echo "$CUR" | grep -E "^curated|tables built|Error|Exception" >> "$REPORT"
check "curated job built every table" "$(echo "$CUR" | grep -oE '[0-9]+/[0-9]+ curated tables built')" "7/7 curated tables built"
check "curated orders: the 60 orders" "$(echo "$CUR" | grep -oE '^curated orders: [0-9]+ rows')" "curated orders: 60 rows"
check "curated products: the 198 products" "$(echo "$CUR" | grep -oE '^curated products: [0-9]+ rows')" "curated products: 198 rows"
T=$SECONDS; CON=$(docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh curated_to_consumption 2>&1); JOB_S+=("curated_to_consumption $((SECONDS - T))")
echo "$CON" | grep -E "^consumption|totals|vs catalog|product_similarity|tables built|Error|Exception" >> "$REPORT"
check "consumption job built every table" "$(echo "$CON" | grep -oE '[0-9]+/[0-9]+ consumption tables built')" "6/6 consumption tables built"
check "souris similaires for every product of the catalog" "$(echo "$CON" | grep -oE 'product_similarity: [0-9]+ products')" "product_similarity: 198 products"
check "every product sold is in the MongoDB catalog" "$(echo "$CON" | grep -oE 'order lines vs catalog: [0-9]+' | grep -oE '[0-9]+$')" 0
PG_TOTALS=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d market -tA -c \
  "SELECT 'orders ' || count(*) FILTER (WHERE status IN ('paid','preparing','delivered')) || ', placed ' || count(*) || ', revenue_cents ' || sum(total_cents) FILTER (WHERE status IN ('paid','preparing','delivered')) FROM orders.orders" | tr -d '\r')
check "KPIs in the lake match PostgreSQL ($PG_TOTALS)" "$(echo "$CON" | grep -oE 'kpis_daily totals: .*' | sed 's/kpis_daily totals: //')" "$PG_TOTALS"
CONS=$(docker compose --profile data run --rm --no-deps minio-init ls consumption 2>&1)
check "consumption holds the 6 Delta tables" "$(for t in kpis_daily orders_hourly warehouse_fill_daily top_products_daily sales_by_category_daily product_similarity; do grep -q "^$t/_delta_log/" <<<"$CONS" || echo "missing $t"; done; echo done)" done

log ""; log "### Data quality report (data/lake/tools/lake_quality.py, docs/qualite-donnees.md)"
QUALITY=$(docker compose exec -T dashboard-api python - --check < data/lake/tools/lake_quality.py 2>&1); QUALITY_RC=$?
echo "$QUALITY" | tee -a "$REPORT"
check "quality report: every objective met" "$QUALITY_RC $(echo "$QUALITY" | grep -oE 'Objectifs atteints : [0-9]+/[0-9]+')" "0 Objectifs atteints : 5/5"
check "quality report lists the reasons of the bad shipments" "$(for r in invalid_json unknown_event_type units_below_1 missing_warehouse_id; do grep -q "events/shipments\` | \`$r\`" <<<"$QUALITY" || echo "missing $r"; done; echo done)" done

log ""; log "### Dashboard API on the lake (tabs 1 and 4)"
# l'étape data ci-dessus a recréé les conteneurs des services (nouvelles IP) : Kong doit les suivre (KONG_DNS_VALID_TTL)
login() { # email mot_de_passe -> "Authorization: Bearer <token>" ; un login raté est affiché avec sa réponse
  local st; st=$(code POST $GW/v1/auth/login -- "{\"email\":\"$1\",\"password\":\"$2\"}")
  if [ "$st" != 200 ]; then
    { echo "login $1 -> $st $(head -c 300 /tmp/smoke_body)"; docker compose ps -a auth-service kong
      docker compose logs --tail 40 auth-service; } 2>&1 | tee -a "$REPORT" >&2
  fi
  echo "Authorization: Bearer $(python3 -c 'import json;print(json.load(open("/tmp/smoke_body")).get("access_token",""))' 2>/dev/null)"
}
# tokens neufs : les jobs Spark ci-dessus durent plus que les 15 minutes de vie d'un token
A=$(login analyst@market.local "$SEED_ANALYST_PASSWORD"); LOG=$(login logistics@market.local "$SEED_LOGISTICS_PASSWORD"); ADM=$(login admin@market.local "$SEED_ADMIN_PASSWORD")
PG_TODAY=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d market -tA -c \
  "SELECT count(*) FROM orders.orders WHERE status IN ('paid','preparing','delivered') AND (created_at AT TIME ZONE 'Europe/Paris')::date = (now() AT TIME ZONE 'Europe/Paris')::date" | tr -d '\r')
check "GET /v1/dashboard/summary as analyst -> 200" "$(code GET $GW/v1/dashboard/summary "$A")" 200
cat /tmp/smoke_body >> "$REPORT"; echo >> "$REPORT"
check "today's orders on the dashboard = PostgreSQL ($PG_TODAY)" "$(python3 -c 'import json;print(json.load(open("/tmp/smoke_body"))["orders_today"])' 2>/dev/null)" "$PG_TODAY"
check "summary says when the lake computed it" "$(python3 -c 'import json;print(json.load(open("/tmp/smoke_body"))["data_as_of"] is not None)' 2>/dev/null)" True
check "hourly orders: 24 points" "$(code GET $GW/v1/dashboard/hourly-orders "$A"; python3 -c 'import json;print(len(json.load(open("/tmp/smoke_body"))))' 2>/dev/null)" "20024"
check "daily history -> 200" "$(code GET "$GW/v1/dashboard/daily?days=14" "$A")" 200
check "top products have catalog names" "$(code GET $GW/v1/dashboard/top-products "$A" > /dev/null; python3 -c 'import json;r=json.load(open("/tmp/smoke_body"));print(all(p["product_name"] for p in r))' 2>/dev/null)" True
check "low stock as logistics -> 200 with names" "$(code GET $GW/v1/dashboard/low-stock "$LOG" > /dev/null; python3 -c 'import json;r=json.load(open("/tmp/smoke_body"));print(len(r) > 0 and all(l["product_name"] and l["warehouse"] for l in r))' 2>/dev/null)" True
check "warehouses: Marseille near saturation" "$(code GET $GW/v1/dashboard/warehouses "$LOG" > /dev/null; python3 -c 'import json;print(",".join(w["warehouse"] for w in json.load(open("/tmp/smoke_body")) if w["near_saturation"]))' 2>/dev/null)" "Marseille Vitrolles"
check "services health as analyst -> 403" "$(code GET $GW/v1/dashboard/services-health "$A")" 403
CUS=$(login client36@example.com "$SEED_CUSTOMER_PASSWORD")
check "souris similaires as customer -> 200" "$(code GET "$GW/v1/dashboard/products/1/similar?limit=4" "$CUS")" 200
check "souris similaires: 4 other mice, scores in 0..1, with reasons" "$(python3 -c 'import json;r=json.load(open("/tmp/smoke_body"))["items"];print(len(r), all(p["product_id"] != 1 and 0 <= p["score"] <= 1 and p["reasons"] for p in r))' 2>/dev/null)" "4 True"

log ""; log "### Performance of the pipelines (docs/performance.md)"
TOTAL_S=0
for j in "${JOB_S[@]}"; do log "batch job ${j% *}: ${j##* } s (container start, Spark start, job)"; TOTAL_S=$((TOTAL_S + ${j##* })); done
log "batch chain (make lake): $TOTAL_S s"
echo "$BATCH
$MBATCH
$STAGE
$CUR
$CON" | grep -E '^(extracted|staged|curated|consumption) .* in [0-9.]+s' | sed 's/^/  /' | tee -a "$REPORT"
check "lake batch chain under 15 minutes" "$([ "$TOTAL_S" -lt 900 ] && echo true || echo "false ($TOTAL_S s)")" true
latency() { # nom en-tête url [corps graphql] : 20 appels via Kong, médiane et p95 du temps de réponse
  local name=$1 h=$2 u=$3 body=${4:-} times=()
  for _ in $(seq 20); do
    if [ -n "$body" ]; then times+=("$(curl -s -o /dev/null -w '%{time_total}' -H "$h" -H 'Content-Type: application/json' --data "$body" "$u")")
    else times+=("$(curl -s -o /dev/null -w '%{time_total}' -H "$h" "$u")"); fi
  done
  printf '%s\n' "${times[@]}" | python3 -c 'import sys,statistics as s;v=sorted(float(x)*1000 for x in sys.stdin if x.strip());print("%.0f %.0f" % (s.median(v), v[int(len(v)*0.95)-1]))' | {
    read -r med p95; log "API $name: median $med ms, p95 $p95 ms over 20 calls" >&2; echo "$med"; }
}
MED=$(latency "GET /v1/dashboard/summary (lake)" "$A" "$GW/v1/dashboard/summary" | tail -1)
latency "GET /v1/dashboard/top-products (lake)" "$A" "$GW/v1/dashboard/top-products" > /dev/null
latency "GET /v1/dashboard/hourly-orders (lake)" "$A" "$GW/v1/dashboard/hourly-orders" > /dev/null
latency "GET /v1/dashboard/warehouses (Stock API, live)" "$LOG" "$GW/v1/dashboard/warehouses" > /dev/null
latency "POST /graphql products (MongoDB)" "$A" "$GW/graphql" '{"query":"{ products(limit: 20) { total items { productId name } } }"}' > /dev/null
check "dashboard summary answers in under 300 ms (median)" "$([ "${MED:-9999}" -lt 300 ] && echo true || echo "false (${MED} ms)")" true

log ""; log "### Real time: Spark streaming KPIs and alerts (spark-alerts)"
SA="docker compose --profile data logs spark-alerts"
wait_for "spark-alerts started" 420 bash -c "$SA 2>/dev/null | grep -q 'streaming_alerts started'"
run "spark-alerts" bash -c "$SA 2>&1 | grep -E 'startup|snapshot|started|Error|Exception' | tail -8"
alerts_of() { code GET "$GW/v1/dashboard/alerts?type=$1&limit=50" "$LOG" > /dev/null; python3 -c 'import json;print(" | ".join(a["message"] for a in json.load(open("/tmp/smoke_body"))))' 2>/dev/null; }
# une alerte par entrepôt et par jour UTC (alert_id) : un lancement qui passe minuit UTC la voit les deux jours
check "warehouse saturation alert at start (Marseille 93 %)" "$(alerts_of warehouse_saturation | grep -o 'Marseille Vitrolles est plein à 93 %' | sort -u)" "Marseille Vitrolles est plein à 93 %"
wait_for "KPIs per minute in the lake" 240 bash -c "curl -s -H '$A' $GW/v1/dashboard/realtime?minutes=10 | python3 -c 'import json,sys;sys.exit(0 if any(m[\"events\"] for m in json.load(sys.stdin)) else 1)'"
check "realtime KPIs per minute -> 200 with events" "$(code GET "$GW/v1/dashboard/realtime?minutes=10" "$A"; python3 -c 'import json;print(any(m["events"] > 0 for m in json.load(open("/tmp/smoke_body"))))' 2>/dev/null)" 200True
python3 -c 'import json;r=json.load(open("/tmp/smoke_body"));print("ingest latency (event to Kafka): avg %.0f ms, max %.0f ms over %d minutes" % (sum(m["avg_ingest_latency_ms"] for m in r)/len(r), max(m["max_ingest_latency_ms"] for m in r), len(r)))' 2>/dev/null | tee -a "$REPORT"
# alertes en direct : un client SSE écoute pendant que le générateur lance un black friday de 90 s
curl -sN --max-time 240 -D /tmp/smoke_sse_headers -H "$LOG" "$GW/v1/dashboard/alerts/stream" > /tmp/smoke_sse 2> /tmp/smoke_sse_err &
SSE_PID=$!
docker compose --profile data run -d --rm --no-deps --name market-black-friday -e MODE=black_friday generator > /dev/null
sleep 90
docker stop market-black-friday > /dev/null 2>&1 || true
wait_for "order spike alert" 180 bash -c "curl -s -H '$LOG' '$GW/v1/dashboard/alerts?type=order_spike' | grep -q order_spike"
check "black friday raises an order_spike alert" "$(alerts_of order_spike | grep -oE 'passages en caisse et commandes en une minute' | head -1)" "passages en caisse et commandes en une minute"
check "abandoned carts of identified customers are detected" "$(alerts_of abandoned_cart | grep -E 'Le client [0-9]+ a laissé' >/dev/null && echo true || echo false)" true
kill $SSE_PID 2>/dev/null; wait $SSE_PID 2>/dev/null
check "SSE stream pushed live alerts through Kong" "$(grep -c '^event: alert' /tmp/smoke_sse | awk '{print ($1 > 0)}')" 1
head -c 600 /tmp/smoke_sse >> "$REPORT"; echo >> "$REPORT"
if ! grep -q '^event: alert' /tmp/smoke_sse; then  # distinguer Kong de l'API
  { echo "--- SSE headers through Kong"; cat /tmp/smoke_sse_headers /tmp/smoke_sse_err
    echo "--- SSE straight to the dashboard API (5 s)"
    docker compose exec -T -e TOKEN="${LOG#Authorization: Bearer }" dashboard-api python -c 'import os, httpx
try:
    with httpx.stream("GET", "http://localhost:8000/v1/dashboard/alerts/stream", headers={"Authorization": "Bearer " + os.environ["TOKEN"]}, timeout=5) as r:
        print(r.status_code, r.headers.get("content-type"))
        for chunk in r.iter_text(): print(repr(chunk))
except Exception as e: print(type(e).__name__, e)'
    echo "--- topic alerts: offsets, then the first messages from the start"
    docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server kafka:9092 --topic alerts
    docker compose exec -T dashboard-api python -c 'import asyncio, aiokafka
async def main():
    c = aiokafka.AIOKafkaConsumer("alerts", bootstrap_servers="kafka:9092", auto_offset_reset="earliest")
    await c.start()
    try:
        batch = await c.getmany(timeout_ms=5000, max_records=3)
        for tp, records in batch.items():
            for r in records: print(tp, r.value[:300])
        print("partitions", c.assignment())
    finally:
        await c.stop()
asyncio.run(main())'
    docker compose logs --tail 15 dashboard-api; } 2>&1 | tee -a "$REPORT"
fi
code GET "$GW/v1/dashboard/alerts?limit=200" "$LOG" > /dev/null
python3 - <<'EOF' 2>/dev/null | tee -a "$REPORT"
import json, statistics
by_type = {}
for a in json.load(open("/tmp/smoke_body")):
    if a.get("latency_ms") is not None:
        by_type.setdefault(a["type"], []).append(a["latency_ms"] / 1000)
for t, v in sorted(by_type.items()):
    print(f"alert latency {t:<22} median {statistics.median(v):6.1f} s over {len(v)} alerts (event time to alert)")
EOF

# ---------------------------------------------------------------- 3. obs
run "3. obs profile: Prometheus, Grafana, OTel, Jaeger, Loki" $DC up -d
wait_for "Prometheus" 120 bash -c "[ \$(curl -s -o /dev/null -w '%{http_code}' http://localhost:9090/-/ready) == 200 ]"
sleep 20
check "Grafana health -> 200" "$(code GET http://localhost:3000/api/health)" 200
check "Jaeger UI -> 200" "$(code GET http://localhost:16686/)" 200
curl -s --max-time 15 http://localhost:9090/api/v1/targets > /tmp/smoke_targets
log ""; log "### Prometheus targets"
python3 - <<'EOF' | tee -a "$REPORT"
import json
for t in json.load(open("/tmp/smoke_targets"))["data"]["activeTargets"]:
    print(f'{t["labels"]["job"]:<16} {t["labels"]["instance"]:<28} {t["health"]} {t.get("lastError", "")}')
EOF
DOWN=$(python3 -c 'import json;print(sum(1 for t in json.load(open("/tmp/smoke_targets"))["data"]["activeTargets"] if t["labels"]["job"]=="services" and t["health"]!="up"))' 2>/dev/null || echo error)
check "all service targets up" "$DOWN" 0
# l'onglet 5 lit le même Prometheus via la Dashboard API (admin seulement)
ADM=$(login admin@market.local "$SEED_ADMIN_PASSWORD")
check "services health as admin: 7 services (2 orders instances), none down" "$(code GET $GW/v1/dashboard/services-health "$ADM" > /dev/null; python3 -c 'import json;r=json.load(open("/tmp/smoke_body"));print(len(r), sorted({h["status"] != "down" for h in r}))' 2>/dev/null)" "7 [True]"
# KPI de performance : règles d'enregistrement de observability/prometheus/kpis.yml, tableau Grafana, route de l'onglet 5
curl -s --max-time 15 http://localhost:9090/api/v1/rules > /tmp/smoke_rules
check "KPI recording rules loaded and evaluated without error" "$(python3 -c 'import json;g=[g for g in json.load(open("/tmp/smoke_rules"))["data"]["groups"] if g["name"]=="kpis"];r=g[0]["rules"] if g else [];print(len(r) >= 18, all(x["health"]=="ok" for x in r))' 2>/dev/null)" "True True"
# lag Kafka des requêtes Spark streaming : Spark ne committe aucun offset dans Kafka, ses jobs les exposent (stream_metrics.py)
promq() { curl -s -G --max-time 15 --data-urlencode "query=$1" http://localhost:9090/api/v1/query; }
spark_queries() { promq 'count(count by (query) (query_topic:spark_kafka_lag:sum))' | python3 -c 'import json,sys;r=json.load(sys.stdin)["data"]["result"];print(r[0]["value"][1] if r else 0)' 2>/dev/null; }
spark_ready() { [ "$(spark_queries)" = 4 ]; }
wait_for "Spark offsets in Prometheus" 90 spark_ready || true
promq 'query_topic:spark_kafka_lag:sum' | python3 -c 'import json,sys;[print("spark lag %-16s %-16s %s messages" % (r["metric"]["query"], r["metric"]["topic"], r["value"][1])) for r in json.load(sys.stdin)["data"]["result"]]' 2>&1 | tee -a "$REPORT"
check "Kafka lag measured for the 4 Spark streaming queries (kafka_to_raw + 3 alert queries)" "$(spark_queries)" 4
check "Grafana has the KPI dashboard" "$(curl -s -o /dev/null -w '%{http_code}' -u "$GRAFANA_ADMIN_USER:$GRAFANA_ADMIN_PASSWORD" http://localhost:3000/api/dashboards/uid/market-kpis)" 200
check "Grafana has the per-role dashboard" "$(curl -s -o /dev/null -w '%{http_code}' -u "$GRAFANA_ADMIN_USER:$GRAFANA_ADMIN_PASSWORD" http://localhost:3000/api/dashboards/uid/market-roles)" 200
check "per-role recording rules loaded and evaluated without error" "$(python3 -c 'import json;g=[g for g in json.load(open("/tmp/smoke_rules"))["data"]["groups"] if g["name"]=="roles"];r=g[0]["rules"] if g else [];print(len(r) >= 11, all(x["health"]=="ok" for x in r))' 2>/dev/null)" "True True"
lake_tables() { promq 'count(table:lake_files:max)' | python3 -c 'import json,sys;r=json.load(sys.stdin)["data"]["result"];print(r[0]["value"][1] if r else 0)' 2>/dev/null; }
lake_ready() { [ "$(lake_tables)" = 3 ]; }
wait_for "Delta file counts in Prometheus" 120 lake_ready || true
check "Delta files measured for the streaming and batch tables (analyst indicator)" "$(lake_tables)" 3
# Prometheus vient de démarrer : un taux sur 1 min demande deux scrapes de Kong avec du trafic entre les deux (chaque appel ci-dessous en fait partie)
wait_for "gateway traffic in the KPIs" 90 bash -c "curl -s -H '$ADM' '$GW/v1/dashboard/performance?minutes=5' | python3 -c 'import json,sys;sys.exit(0 if any(i[\"id\"]==\"gateway_rps\" and (i[\"value\"] or 0) > 0 for i in json.load(sys.stdin)[\"indicators\"]) else 1)'"
check "performance KPIs as admin: 11 indicators, gateway traffic measured" "$(code GET "$GW/v1/dashboard/performance?minutes=5" "$ADM" > /dev/null; python3 -c 'import json;r=json.load(open("/tmp/smoke_body"))["indicators"];print(len(r), any(i["id"]=="gateway_rps" and (i["value"] or 0) > 0 for i in r))' 2>/dev/null)" "11 True"
check "performance KPIs as analyst -> 403" "$(code GET $GW/v1/dashboard/performance "$A")" 403

# ---------------------------------------------------------------- 4. Saga, charge, pannes
# Après les contrôles du lake exprès : ils comptent les 60 commandes du seed.
log ""; log "### Order Saga (reserve stock -> pay -> confirm, or compensate)"
ADM=$(login admin@market.local "$SEED_ADMIN_PASSWORD"); LOG=$(login logistics@market.local "$SEED_LOGISTICS_PASSWORD")
CUS=$(login client36@example.com "$SEED_CUSTOMER_PASSWORD"); A=$(login analyst@market.local "$SEED_ANALYST_PASSWORD")
PSQL="docker compose exec -T postgres psql -U $POSTGRES_USER -d market -tA"
stock_of() { $PSQL -c "SELECT sum(quantity) FROM inventory.stock WHERE product_id = $1" | tr -d '\r '; }
field() { python3 -c "import json;print(json.load(open('/tmp/smoke_body')).get('$1'))" 2>/dev/null; }
saga_of() { code GET "$GW/v1/orders/$1" "$ADM" > /dev/null; python3 -c 'import json;print(" ".join(s["step"] + ":" + s["outcome"] for s in json.load(open("/tmp/smoke_body"))["saga"]))' 2>/dev/null; }
S1=$(stock_of 1)
check "customer places their own order -> 201" "$(code POST $GW/v1/orders "$CUS" "Idempotency-Key: smoke-0003" -- '{"items":[{"product_id":1,"quantity":2}]}')" 201
O1=$(field id)
check "the order is paid, for customer 36, at the catalog price" "$(field status) $(field customer_id) $(field total_cents)" "paid 36 7998"
check "Saga trace: reserve, pay, confirm" "$(saga_of "$O1")" "reserve_stock:ok pay:ok confirm:ok"
check "stock of product 1 went down by 2" "$(( S1 - $(stock_of 1) ))" 2
check "same Idempotency-Key again -> 200, same order" "$(code POST $GW/v1/orders "$CUS" "Idempotency-Key: smoke-0003" -- '{"items":[{"product_id":1,"quantity":2}]}') $(field id)" "200 $O1"
check "stock not taken twice" "$(( S1 - $(stock_of 1) ))" 2
S11=$(stock_of 11)
check "order above 200 EUR -> 201 payment_failed" "$(code POST $GW/v1/orders "$ADM" "Idempotency-Key: smoke-0004" -- '{"customer_id":5,"items":[{"product_id":11,"quantity":2}]}') $(field status)" "201 payment_failed"
O2=$(field id)
check "Saga trace: reserve, payment refused, stock released (compensation)" "$(saga_of "$O2")" "reserve_stock:ok pay:failed release_stock:compensated"
check "stock of product 11 back to where it was" "$(stock_of 11)" "$S11"
check "more than the stock -> 409, order cancelled" "$(code POST $GW/v1/orders "$ADM" "Idempotency-Key: smoke-0005" -- '{"customer_id":5,"items":[{"product_id":2,"quantity":20},{"product_id":2,"quantity":20},{"product_id":2,"quantity":20},{"product_id":2,"quantity":20}]}')" 409
check "payments of the refused order, as analyst -> 1 failed payment" "$(code GET "$GW/v1/payments?order_id=$O2" "$A" > /dev/null; python3 -c 'import json;print(",".join(p["status"] + ":" + str(p["failure_reason"]) for p in json.load(open("/tmp/smoke_body"))))' 2>/dev/null)" "failed:amount_above_limit"
sleep 5
OFFS() { docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic "$1" 2>/dev/null | awk -F: '{s += $3} END {print s + 0}'; }
check "order, payment and stock events are in Kafka" "$([ "$(OFFS orders)" -ge 5 ] && [ "$(OFFS payments)" -ge 2 ] && [ "$(OFFS inventory)" -ge 3 ] && echo true || echo "false (orders $(OFFS orders), payments $(OFFS payments), inventory $(OFFS inventory))")" true
TR=$(curl -s --max-time 15 "http://localhost:16686/api/traces?service=orders-service&limit=200&lookback=1h")
check "Jaeger has the Saga spans (orders -> stock, payment)" "$(echo "$TR" | python3 -c 'import json,sys;ops={s["operationName"] for t in json.load(sys.stdin)["data"] for s in t["spans"]};print(all(o in ops for o in ("saga reserve_stock","saga pay","saga confirm","saga release_stock")))' 2>/dev/null)" True
{ echo "--- Jaeger services: $(curl -s --max-time 10 http://localhost:16686/api/services)"
  echo "--- orders-service operations: $(curl -s --max-time 10 http://localhost:16686/api/services/orders-service/operations | head -c 1500)"
  echo "--- traces returned: $(echo "$TR" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["data"]))' 2>&1)"
  docker compose --profile obs logs --tail 15 otel-collector 2>&1; docker compose logs --tail 400 orders-service 2>&1 | grep -iE 'otel|opentelemetry|export|grpc' | tail -10; } >> "$REPORT"

log ""; log "### Load test (k6): Saga and databases under load, then integrity checks (ci/load)"
# budgets de latence du runner partagé (p95 des commandes de 0,3 à 5,2 s entre deux lancements, même code) : seul un blocage échoue ici ; `make load` sur une
# machine dédiée garde 1 s / 500 ms. Les erreurs, la rupture de stock, le quota et les 11 règles d'intégrité restent stricts.
T=$SECONDS; LOAD=$(ORDERS_P95_MS=10000 READS_P95_MS=5000 bash ci/load/run.sh 2>&1); LOAD_RC=$?
echo "$LOAD" | grep -vE '^\s*$' | tail -45 | tee -a "$REPORT"
log "load test took $((SECONDS - T)) s"
check "k6 thresholds met (p95, errors, sold out, gateway quota)" "$(echo "$LOAD" | grep -oE 'k6 exit code: [0-9]+')" "k6 exit code: 0"
check "integrity after the load test: 0 violations" "$(echo "$LOAD" | grep -oE 'integrity: [0-9]+ violations')" "integrity: 0 violations"
check "load test passed" "$LOAD_RC" 0
# la même charge vue en direct par Prometheus (onglet 5 et Grafana) : pics des 5 dernières minutes
ADM=$(login admin@market.local "$SEED_ADMIN_PASSWORD")
code GET "$GW/v1/dashboard/performance?minutes=5" "$ADM" > /dev/null
python3 - <<'EOF' 2>/dev/null | tee -a "$REPORT"
import json
for i in json.load(open("/tmp/smoke_body"))["indicators"]:
    known = [v for v in i["values"] if v is not None]
    peak = max(known) if known else None
    print(f'live KPI {i["id"]:<20} peak {peak!s:>10} {i["unit"]:<6} objective {i["objective"]}')
EOF
check "Prometheus saw the load: more than 5 orders/s at the peak" "$(python3 -c 'import json;r={i["id"]:i for i in json.load(open("/tmp/smoke_body"))["indicators"]};print(max(v or 0 for v in r["orders_per_s"]["values"]) > 5)' 2>/dev/null)" True
# la requête de KPI de spark-alerts a 1 à 3 min de retard sur le runner CI (voir la latence de order_spike plus haut) :
# l'alerte est arrivée 84 s après le test de charge dans un lancement réussi, donc 120 s était trop juste
wait_for "payment_failure alert" 300 bash -c "curl -s -H '$LOG' '$GW/v1/dashboard/alerts?type=payment_failure' | grep -q payment_failure" || {
  code GET "$GW/v1/dashboard/realtime?minutes=15" "$A" > /dev/null
  python3 -c 'import json;[print("minute %s: %d payments, %d failed" % (m["window_start"], m["payments"], m["payments_failed"])) for m in json.load(open("/tmp/smoke_body")) if m["payments"]]' 2>&1 | tee -a "$REPORT"
  docker compose --profile data logs spark-alerts 2>&1 | grep -E "batch|Exception|started" | tail -25 | tee -a "$REPORT"; }
check "refused payments under load raise a payment_failure alert" "$(alerts_of payment_failure | grep -E 'paiements ont échoué' >/dev/null && echo true || echo false)" true
check "the hot product selling out raises a low_stock alert" "$(alerts_of low_stock | grep . >/dev/null && echo true || echo false)" true

log ""; log "### Failure test 1: payment service down during an order"
docker compose stop payment-service >> "$REPORT" 2>&1
T0=$(date +%s%N)
check "order while payment is down -> 503 (no hanging)" "$(code POST $GW/v1/orders "$ADM" "Idempotency-Key: smoke-0006" -- '{"customer_id":6,"items":[{"product_id":12,"quantity":1}]}')" 503
log "answered in $(( ($(date +%s%N) - T0) / 1000000 )) ms: $(head -c 200 /tmp/smoke_body)"
O3=$($PSQL -c "SELECT order_id FROM orders.idempotency_keys WHERE key = 'smoke-0006'" | tr -d '\r ')
check "the order is kept pending, stock reserved, failed step in its trace" "$(code GET "$GW/v1/orders/$O3" "$ADM" > /dev/null; field status) $(saga_of "$O3")" "pending reserve_stock:ok pay:failed"
docker compose start payment-service >> "$REPORT" 2>&1
T0=$SECONDS
wait_for "Saga resumed by the recovery task" 180 bash -c "curl -s -H '$ADM' $GW/v1/orders/$O3 | grep -q '\"status\":\"paid\"'"
log "order $O3 paid $((SECONDS - T0)) s after the payment service was started again"
check "after the restart the order ends paid, without a client retry" "$(code GET "$GW/v1/orders/$O3" "$ADM" > /dev/null; field status)" paid
check "one payment only" "$($PSQL -c "SELECT count(*) FROM payments.payments WHERE order_id = $O3" | tr -d '\r ')" 1

log ""; log "### Catalog mutations (catalog_manager, GraphQL): create, update, archive, delete"
# après les contrôles du lake exprès : ils comptent les 198 souris. Le produit 18 est dans 3 commandes du seed.
CAT=$(login catalog@market.local "$SEED_CATALOG_MANAGER_PASSWORD")
gq() { # en-tête (vide = visiteur) requête -> réponse dans /tmp/smoke_body
  local body; body=$(python3 -c 'import json,sys;print(json.dumps({"query": sys.argv[1]}))' "$2")
  if [ -n "$1" ]; then code POST $GW/graphql "$1" -- "$body"; else code POST $GW/graphql -- "$body"; fi > /dev/null
}
jq_() { python3 -c "import json;d=json.load(open('/tmp/smoke_body'));print(d['errors'][0]['extensions']['code'] if d.get('errors') else $1)" 2>/dev/null; }
EV0=$(OFFS product_updated)
gq "$CAT" 'mutation { createProduct(input: {name: "Souris smoke", category: "Souris gamer filaire", priceCents: 4990, tags: ["smoke"], attributes: {dpi_max: 12000}}) { productId status priceCents } }'
NP=$(jq_ 'd["data"]["createProduct"]["productId"]')
check "createProduct as catalog_manager -> new id after the 198 mice, active" "$(jq_ '(d["data"]["createProduct"]["productId"] > 198, d["data"]["createProduct"]["status"])')" "(True, 'active')"
check "the new product has an empty stock line in each of the 3 warehouses" "$($PSQL -c "SELECT count(*) || ' ' || sum(quantity) FROM inventory.stock WHERE product_id = ${NP:-0}" | tr -d '\r')" "3 0"
gq "" "{ product(productId: ${NP:-0}) { name } }"
check "a visitor sees the new product in the shop" "$(jq_ 'd["data"]["product"]["name"]')" "Souris smoke"
sleep 6  # le catalogue garde les totaux de stock 5 s
gq "" '{ product(productId: 2) { stock } }'
check "a visitor sees the total stock of a product, from the inventory service" "$(jq_ 'd["data"]["product"]["stock"]')" "$(stock_of 2)"
gq "$CAT" "mutation { updateProduct(productId: ${NP:-0}, input: {priceCents: 5490}) { priceCents } }"
check "updateProduct changes the price" "$(jq_ 'd["data"]["updateProduct"]["priceCents"]')" 5490
gq "$CAT" "mutation { archiveProduct(productId: ${NP:-0}) { status } }"
check "archiveProduct -> inactive" "$(jq_ 'd["data"]["archiveProduct"]["status"]')" inactive
gq "" "{ product(productId: ${NP:-0}) { name } }"
check "an archived product is hidden from visitors" "$(jq_ 'd["data"]["product"]')" None
gq "$CAT" "mutation { deleteProduct(productId: ${NP:-0}) { deleted status } }"
check "deleteProduct of a product never ordered -> deleted" "$(jq_ 'd["data"]["deleteProduct"]["deleted"]')" True
check "it is gone from MongoDB" "$($MONGO "db.catalog.countDocuments({product_id: ${NP:-0}})" 2>&1 | tail -1 | tr -d '\r ')" 0
check "its empty stock lines are gone too" "$($PSQL -c "SELECT count(*) FROM inventory.stock WHERE product_id = ${NP:-0}" | tr -d '\r ')" 0
gq "$CAT" 'mutation { deleteProduct(productId: 18) { deleted status } }'
check "deleteProduct of an ordered product -> archived instead (orders API)" "$(jq_ '(d["data"]["deleteProduct"]["deleted"], d["data"]["deleteProduct"]["status"])')" "(False, 'inactive')"
gq "$CAT" 'mutation { updateProduct(productId: 18, input: {status: active}) { status } }'
check "product 18 back on sale" "$(jq_ 'd["data"]["updateProduct"]["status"]')" active
gq "$CAT" 'mutation { createProduct(input: {name: "x", category: "x", priceCents: -1}) { productId } }'
check "negative price -> BAD_USER_INPUT" "$(jq_ 'None')" BAD_USER_INPUT
check "catalog_manager cannot change stock itself -> 403 (the catalog uses its service account)" "$(code PUT $GW/v1/inventory/1 "$CAT" -- '{"warehouse_id":1,"quantity":5}')" 403
sleep 3
check "5 product_updated events in Kafka (create, update, archive, archive, back on sale)" "$(( $(OFFS product_updated) - EV0 ))" 5
check "no event left waiting in the MongoDB documents" "$($MONGO 'db.catalog.countDocuments({"outbox.0": {$exists: true}})' 2>&1 | tail -1 | tr -d '\r ')" 0

log ""; log "### Service events in the lake: staging checks them against the contracts"
sleep 15  # kafka_to_raw écrit raw toutes les 10 s
STAGE2=$(docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging 2>&1)
echo "$STAGE2" | grep -E "^staged events" >> "$REPORT"
for t in orders payments inventory product_updated; do
  check "events/$t staged, none quarantined" "$(echo "$STAGE2" | grep -oE "^staged events/$t: read [0-9]+, valid [0-9]+, quarantined [0-9]+" | awk '{print ($6 + 0 > 0 && $NF == 0)}')" 1
done

log ""; log "### Failure test 2: the whole Kafka cluster down (outbox)"
docker compose stop kafka kafka-2 kafka-3 >> "$REPORT" 2>&1
ADM=$(login admin@market.local "$SEED_ADMIN_PASSWORD")
check "order while Kafka is down -> 201 paid (Kafka is not on the request path)" "$(code POST $GW/v1/orders "$ADM" "Idempotency-Key: smoke-0007" -- '{"customer_id":7,"items":[{"product_id":13,"quantity":1}]}') $(field status)" "201 paid"
sleep 3
WAITING=$($PSQL -c "SELECT count(*) FROM orders.outbox WHERE published_at IS NULL" | tr -d '\r ')
check "its events wait in the outbox" "$([ "${WAITING:-0}" -ge 2 ] && echo true || echo "false ($WAITING)")" true
docker compose start kafka kafka-2 kafka-3 >> "$REPORT" 2>&1
T0=$SECONDS
wait_for "outbox emptied after Kafka is back" 180 bash -c "[ \$($PSQL -c 'SELECT (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)' | tr -d '\r ') = 0 ]"
log "outbox empty $((SECONDS - T0)) s after Kafka was started again"
check "every event published once Kafka is back" "$($PSQL -c 'SELECT count(*) FROM orders.outbox WHERE published_at IS NULL' | tr -d '\r ')" 0

log ""; log "### Failure test 2b: one Kafka broker of 3 down (replication, ci/load/kafka-failover.sh)"
KFO=$(bash ci/load/kafka-failover.sh 2>&1); KFO_RC=$?
echo "$KFO" | tee -a "$REPORT"
check "orders paid while broker 1 was down" "$(echo "$KFO" | grep -cE 'order [0-9]+ -> 201 [0-9]+ paid')" 5
check "no event left in the outboxes with broker 1 down" "$(echo "$KFO" | grep -oE 'events still waiting in the outboxes: [0-9]+')" "events still waiting in the outboxes: 0"
check "broker 1 back in sync" "$(echo "$KFO" | grep -c 'kafka back in sync after')" 1
check "kafka failover test passed" "$KFO_RC" 0

log ""; log "### Failure test 3: an orders-service instance down under load (high availability, ci/load/failover.sh)"
# commandes via Kong pendant 90 s ; une instance est arrêtée puis redémarrée, l'autre tuée puis redémarrée.
# Budget de latence plus large que sur un portable (runner partagé, nouvelles tentatives du client comprises) ; échecs et intégrité restent stricts.
T=$SECONDS; FO=$(ORDERS_P95_MS=6000 bash ci/load/failover.sh 2>&1); FO_RC=$?
echo "$FO" >> "$REPORT"
log "failover test took $((SECONDS - T)) s"
echo "$FO" | grep -E "^\[|^orders:|^answers by|^gateway errors|^POST|^integrity" | tee -a "$REPORT"
check "no order failed while an instance was stopped, then killed" "$(echo "$FO" | grep -oE 'FAILED [0-9]+; reads FAILED [0-9]+')" "FAILED 0; reads FAILED 0"
check "Kong used both instances" "$(echo "$FO" | grep -oE 'answers_by_instance\{instance:orders-[12]\} ok' | wc -l | tr -d ' ')" 2
check "the stopped instance is back in Kong's rotation before the other is killed" "$(echo "$FO" | grep -c 'back in the rotation: orders-1=HEALTHY orders-2=HEALTHY')" 1
check "both instances healthy again in Kong" "$(echo "$FO" | grep -c 'after: orders-1=HEALTHY orders-2=HEALTHY')" 1
check "integrity after the failover test: 0 violations" "$(echo "$FO" | grep -oE 'integrity: [0-9]+ violations')" "integrity: 0 violations"
check "failover test passed" "$FO_RC" 0

# ---------------------------------------------------------------- résumé
run "containers" $DC ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
while IFS='|' read -r svc state status; do
  if { [ "$state" != running ] && ! [[ "$state" == exited && "$status" == *"Exited (0)"* ]]; } || [[ "$status" =~ unhealthy|Restarting ]]; then
    run "logs of $svc ($status)" $DC logs --tail 60 "$svc"
  fi
done < <($DC ps -a --format '{{.Service}}|{{.State}}|{{.Status}}')

log ""; log "=== $PASS/$((PASS + FAIL)) checks passed ==="
for f in "${FAILED[@]}"; do log "FAIL: $f"; done
log "Report: $REPORT"
if [ "$FAIL" -ne 0 ] && [ -n "${CI:-}" ]; then echo "----- full report -----"; cat "$REPORT"; fi
[ "$FAIL" -eq 0 ]
