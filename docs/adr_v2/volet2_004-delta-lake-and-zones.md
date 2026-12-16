# ADR-004 : Delta Lake sur MinIO, organisé en quatre zones
# Volet 2 : Data Lake
## Contexte

Les événements arrivent en continu depuis Kafka et les données opérationnelles sont extraites en batch depuis PostgreSQL. Les analystes ont besoin de tables propres et requêtables ; la logistique a besoin des taux de remplissage en quelques secondes. Les fichiers ne doivent jamais être à moitié écrits, et il faut pouvoir revenir à une version antérieure d'une table. Les données personnelles (email client) ne doivent pas arriver en clair dans les zones analytiques.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| Fichiers Parquet simples sur MinIO | Simple, en colonnes | Pas de transactions : un job qui plante laisse des fichiers partiels ; pas d'historique |
| Delta Lake sur MinIO | Commits ACID, time travel, MERGE, sink streaming idempotent, natif dans Spark | Les petits fichiers demandent une compaction régulière |
| Apache Iceberg sur MinIO | Mêmes garanties, indépendant du moteur | Demande un service de catalogue ; moins direct avec notre setup Spark |

## Décision

Delta Lake sur MinIO (API S3), quatre buckets :

- **raw** : les données telles que reçues, en append only, jamais modifiées ;
- **staging** : typées, dédoublonnées sur `event_id`, contrôles qualité, lignes rejetées vers `quarantine`, email remplacé par un hash SHA-256 salé ;
- **curated** : tables métier jointes ;
- **consumption** : agrégats pour le dashboard.

Une ligne ne passe à la zone suivante qu'après avoir passé les contrôles de sa zone. Chaque job met à jour `lake/catalog.yaml` (source, propriétaire, zone, dernière mise à jour).

## Conséquences

- Delta + checkpoint Spark donnent des écritures exactly-once dans le lake (voir ADR-006).
- Le time travel est montré en démo (`VERSION AS OF`).
- Le streaming crée beaucoup de petits fichiers : un job de compaction (`OPTIMIZE`) tourne sur curated et consumption.
- Plan B : Iceberg, si un catalogue partagé avec un autre moteur devient nécessaire.

## Mise à jour 2026-11-30 : images MinIO

Les images `minio/minio` et `minio/mc` ont été retirées de Docker Hub et de quay.io en septembre 2026 (le projet a été archivé). On garde MinIO, comme le demande l'énoncé, avec :

- `cgr.dev/chainguard/minio:latest` : MinIO recompilé depuis les sources par Chainguard, gratuit ; seul le tag `latest` est gratuit, donc la version n'est pas figée ;
- `lake/tools` : une petite image Python (boto3) qui crée les buckets des zones et liste les objets, à la place de `mc`.

Plan B si l'image Chainguard change : le fork `pgsty/silo`, ou un autre stockage compatible S3 (Garage, SeaweedFS) ; le code n'utilise que l'API S3.
