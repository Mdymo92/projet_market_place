# ADR-006 : Spark Structured Streaming en exactly-once vers Delta, et là où on ne fait pas de streaming
# Volet 4 : Realtime
- Statut : proposée
- Date : 2026-11-13
- Responsable : Ilyes
- Volet : 4 (temps réel)

## Contexte

Kafka transporte les clics, les commandes, les paiements, les mouvements de stock et les expéditions. La logistique et le paiement ont besoin d'alertes en quelques secondes ; les analystes se contentent de données de moins d'une minute ; l'équipe catalogue n'a pas besoin de streaming. Si le job plante, il doit reprendre là où il s'est arrêté, sans perdre ni compter deux fois un événement.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| Spark Structured Streaming | Fenêtres, watermark, état, checkpoint ; même moteur que le batch ; sink Delta natif | Latence du micro-batch (des secondes, pas des millisecondes) |
| Apache Flink | Latence la plus faible, état riche | Un deuxième moteur à apprendre et à faire tourner |
| Kafka Streams | Léger, dans un service | Java uniquement, pas d'écriture directe dans le lake |

Niveau de livraison : at-least-once avec dédoublonnage, ou exactly-once de bout en bout.

## Décision

- Spark Structured Streaming, checkpoints sur MinIO.
- **Exactly-once vers le lake** : les offsets Kafka sont stockés dans le checkpoint et le sink Delta commit chaque micro-batch une seule fois (idempotent sur le batch id).
- **At-least-once pour les alertes** écrites dans le topic `alerts`, avec un `alert_id` déterministe ; le dashboard supprime les doublons.
- Fenêtres glissantes d'une minute avec un watermark de deux minutes pour les KPI ; session windows de 30 minutes pour les paniers abandonnés ; Kafka partitionné par `warehouse_id` pour le stock et les expéditions.
- Pas de streaming pour l'équipe catalogue (simple API) et des micro-batchs de 30 s à 1 min pour les analystes (voir `docs/architecture/justification.md`, section 5).

## Conséquences

- Démo : tuer le conteneur de streaming, le redémarrer, les comptes dans le lake sont identiques au nombre de messages Kafka.
- Le lag, les messages par seconde et les erreurs sont dans Grafana (kafka-exporter + métriques Spark) ; ajouter des partitions fait baisser le lag.
- Plan B si la latence ne suffit pas : baisser l'intervalle du trigger, ou déplacer l'alerte de paiement dans un petit service consumer Kafka.
