#!/usr/bin/env bash
# Restaure les dernières sauvegardes et affiche le nombre de lignes, pour prouver que la restauration marche (volet 1).
# Démo : make backup -> supprimer des lignes -> make restore -> les comptes sont revenus.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

pg=$(ls -t backups/postgres-*.dump | head -1)
mg=$(ls -t backups/mongo-*.archive | head -1)
echo "Restoring $pg and $mg"

# Avec --clean, pg_restore tente de supprimer la clé primaire et les index de chaque partition de orders.orders,
# ce que PostgreSQL refuse (ils appartiennent à la table mère, supprimée et recréée juste après avec ses
# partitions) : ces erreurs sont sans effet sur les données, mais pg_restore sort en erreur et set -e arrêtait le
# script avant MongoDB. On ignore ces deux erreurs-là, et seulement elles.
log=$(mktemp)
if ! docker compose exec -T postgres pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists < "$pg" 2> "$log"; then
  if grep "error:" "$log" | grep -vE "cannot drop inherited constraint|cannot drop index .* because index .* requires it" | grep -q .; then
    cat "$log" >&2
    rm -f "$log"
    exit 1
  fi
  echo "pg_restore : $(grep -c 'error:' "$log") suppressions de contraintes ou d'index de partition ignorées (sans effet)"
fi
rm -f "$log"

docker compose exec -T mongo mongorestore --quiet --archive --drop \
  -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" --authenticationDatabase admin < "$mg"

docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
  "SELECT 'orders' AS t, count(*) FROM orders.orders UNION ALL SELECT 'stock', count(*) FROM inventory.stock;"
docker compose exec -T mongo mongosh --quiet -u "$MONGO_ROOT_USER" -p "$MONGO_ROOT_PASSWORD" \
  --authenticationDatabase admin --eval 'db.getSiblingDB("market").catalog.countDocuments()'
