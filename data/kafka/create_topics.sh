#!/usr/bin/env bash
# Crée les topics Kafka utilisés par la plateforme (la création automatique est désactivée exprès).
# Partitionnement : inventory et shipments ont pour clé warehouse_id (voir l'ADR sur le partitionnement Kafka).
# Haute disponibilité : 3 réplicas par partition (un sur chaque broker) et min.insync.replicas=2, donc avec
# acks=all une écriture est confirmée par 2 brokers au moins et le cluster continue de fonctionner avec un broker tombé.
set -euo pipefail

BOOTSTRAP="${KAFKA_BOOTSTRAP:-kafka:9092,kafka-2:9092,kafka-3:9092}"
RF="${KAFKA_REPLICATION_FACTOR:-3}"
MIN_ISR="${KAFKA_MIN_INSYNC_REPLICAS:-2}"
KT=/opt/kafka/bin/kafka-topics.sh

create() {
  local topic="$1" partitions="$2"
  "$KT" --bootstrap-server "$BOOTSTRAP" --create --if-not-exists \
    --topic "$topic" --partitions "$partitions" --replication-factor "$RF" \
    --config min.insync.replicas="$MIN_ISR"
}

create clicks 6
create orders 3
create payments 3
create inventory 3
create shipments 3
create alerts 1
create product_updated 1

"$KT" --bootstrap-server "$BOOTSTRAP" --describe --topic orders
"$KT" --bootstrap-server "$BOOTSTRAP" --list
echo "topics ready"
