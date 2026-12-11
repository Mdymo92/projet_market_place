# Catalogue de données du lake

Une fiche par table Delta du lake (MinIO, `s3a://<zone>/...`). Chaque fiche dit ce que contient la table, d'où elle vient, qui l'écrit et qui la lit, comment elle est partitionnée, ses colonnes, ses contrôles qualité et ses données personnelles.

Écrit à partir du code des jobs (`data/spark/jobs/`), des contrats (`contracts/events/`) et des migrations PostgreSQL (`services/*/alembic/versions/`). `ci/tests/test_data_catalog.py` échoue si un job écrit une table qui n'a pas de fiche, ou si une fiche décrit une table qu'aucun job n'écrit. Mis à jour le 5 décembre 2026 (catalogue MongoDB).

| Zone | Fichier | Tables |
| --- | --- | --- |
| raw | [raw.md](raw.md) | 12 : les événements Kafka, 8 copies de tables PostgreSQL, le catalogue MongoDB, les 2 journaux d'extraction |
| staging | [staging.md](staging.md) | 16 : 6 topics, 8 tables PostgreSQL, le catalogue MongoDB, le journal des passages en staging |
| quarantine | [quarantine.md](quarantine.md) | 15 : les lignes rejetées de chaque table de staging |
| curated | [curated.md](curated.md) | 7 : commandes, lignes de commande, stock par jour, sessions, produits vus par session, expéditions, produits |
| consumption | [consumption.md](consumption.md) | 8 : 6 tables du batch (dont les souris similaires), 2 tables du temps réel |

Les buckets `checkpoints` (état des requêtes Spark Streaming) et `backups` ne contiennent pas de tables de données : pas de fiche.

## Le chemin des données

```mermaid
flowchart LR
  K[Kafka<br/>6 topics] -->|kafka_to_raw<br/>continu| RE[raw/events]
  PG[(PostgreSQL<br/>orders, inventory, payments)] -->|batch_postgres_to_raw<br/>make lake-extract| RP[raw/postgres/...]
  MG[(MongoDB<br/>catalog)] -->|batch_mongo_to_raw<br/>make lake-extract-catalog| RM[raw/mongo/catalog]
  RE -->|raw_to_staging| SE[staging/events/topic]
  RP -->|raw_to_staging| SP[staging/postgres/...]
  RE -.rejets.-> Q[quarantine/...]
  RP -.rejets.-> Q
  RM -->|raw_to_staging| SM[staging/mongo/catalog]
  RM -.rejets.-> Q
  SE -->|staging_to_curated| C[curated/orders, order_lines,<br/>stock_daily, sessions, session_products,<br/>shipments, products]
  SP --> C
  SM --> C
  C -->|curated_to_consumption| CB[consumption/kpis_daily, orders_hourly,<br/>warehouse_fill_daily, top_products_daily,<br/>sales_by_category_daily, product_similarity]
  K -->|streaming_alerts<br/>continu| CR[consumption/realtime_kpis, alerts]
  CB --> API[Dashboard API<br/>onglets 1 et 4]
  CR --> API
```

`make lake` lance les cinq jobs batch dans l'ordre : `lake-extract`, `lake-extract-catalog`, `lake-staging`, `lake-curated`, `lake-consumption`. Les deux jobs continus tournent dans les conteneurs `spark-streaming` (`kafka_to_raw`) et `spark-alerts` (`streaming_alerts`).

## Règles communes à toutes les tables

- **Format :** Delta Lake 3.2 (Spark 3.5), sur MinIO. La Dashboard API lit la zone consumption avec `deltalake` (delta-rs), sans Spark.
- **Heure :** les horodatages (`timestamp`) sont en UTC (`spark.sql.session.timeZone UTC`). Les jours et heures montrés aux gens (`order_date`, `order_hour`, `session_date`, `shipment_date`, `day` du batch) sont ceux de Paris (`LAKE_TZ=Europe/Paris`). Les colonnes de date techniques (`ingest_date`, `snapshot_date`, `event_date`) sont des jours UTC.
- **Argent :** en centimes entiers (`long`), jamais de nombres à virgule. Les taux sont entre 0 et 1.
- **Données personnelles :** l'email et le nom des clients n'existent que dans `raw/postgres/orders/customers`. Dès staging, l'email devient `email_hash` = SHA-256(`LAKE_HASH_SALT` + email en minuscules sans espaces) et le nom disparaît. Les autres tables ne portent que des identifiants (`customer_id`, `session_id`).
- **raw n'est jamais modifié :** on ne fait qu'ajouter. Tout le reste peut être recalculé à partir de raw.
- **Rien n'est perdu sans trace :** pour chaque table de staging, lignes lues = valides + quarantaine + doublons retirés (journal `staging/_runs`).
- **Responsable :** Ilyes écrit et maintient toutes les tables du lake. Les sources appartiennent aux services : Philip pour les tables PostgreSQL, le catalogue MongoDB et les événements commandes, paiements, stock et catalogue ; le générateur (Ilyes) pour les clics et les expéditions.

## Comment lire une fiche

| Champ | Sens |
| --- | --- |
| Contenu | Ce que la table décrit, en une phrase |
| Une ligne = | Le grain : ce que représente exactement une ligne |
| Écrite par | Le job, sa commande et son mode d'écriture (ajout, MERGE, réécriture) |
| Partition | La ou les colonnes de partition Delta |
| Clé | Les colonnes uniques dans la table (ou dans une partition) |
| Lue par | Les jobs, routes d'API ou onglets qui s'en servent |
| Historique | Ce qui est gardé d'un lancement à l'autre |
| Données personnelles | Ce que la table contient sur une personne |
| Contrôles | Les vérifications qui décident si une ligne entre (staging) ou les règles de calcul (curated, consumption) |

Types des colonnes : ceux de Spark (`string`, `int`, `long`, `double`, `boolean`, `date`, `timestamp`).

## État actuel des sources

Tant que le Saga de commande n'existe pas (Philip, prévu le 7 décembre), les services ne publient aucun événement : le générateur n'envoie que des clics et des expéditions. Les tables `staging/events/orders`, `payments`, `inventory` et `product_updated` n'existent donc pas encore (une table n'est créée qu'avec sa première ligne), comme `staging/postgres/orders/saga_log`, `inventory/reservations` et `payments/payments` et leurs quarantaines, tant que leurs tables PostgreSQL sont vides. Restent aussi à 0 les colonnes `orders`, `revenue_cents`, `payments` et `payments_failed` de `consumption/realtime_kpis`. Les commandes du batch viennent des tables PostgreSQL remplies par `make seed`.

## Limites connues

- Les tables `staging/postgres/orders/saga_log`, `inventory/reservations` et `payments/payments` sont contrôlées mais ne sont encore lues par aucune table curated. Elles serviront à l'analyse du Saga.
- Les jours des tables temps réel (`day` de `consumption/realtime_kpis` et `consumption/alerts`) sont des jours UTC, pas des jours de Paris. Sans effet sur l'API, qui filtre sur `window_start` et `at`, mais à corriger si un jour on lit ces tables par jour.
- curated et consumption sont réécrites entièrement à chaque lancement : suffisant à ce volume, à rendre incrémental si les données grossissent.
