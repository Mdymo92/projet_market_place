#!/usr/bin/env bash
# Creates the Kafka topics used by the platform (auto-create is disabled on purpose).
# Partitioning: inventory and shipments are keyed by warehouse_id (see ADR on Kafka partitioning).
# High availability: 3 replicas per partition (one on each broker) and min.insync.replicas=2, so with
# acks=all a write is confirmed by 2 brokers at least and the cluster keeps working with one broker down.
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
