# Zone quarantine

Les lignes qui ont raté au moins un contrôle en passant de raw à staging, avec la liste des contrôles ratés. Rien n'est jeté sans trace : une ligne corrigée à la source peut être rejouée. Il y a une table de quarantaine pour chaque table de staging, au même chemin. [Retour au catalogue](README.md)

Toutes ces tables sont écrites par `raw_to_staging.py` (`make lake-staging`) et lues par le rapport qualité (`data/lake/tools/lake_quality.py`, voir [`docs/qualite-donnees.md`](../../../docs/qualite-donnees.md)), qui compte les lignes par contrôle raté. Responsable : Ilyes.

## Événements : `quarantine/events/<topic>`

Une table par topic, avec les mêmes colonnes :

- `quarantine/events/clicks`
- `quarantine/events/orders`
- `quarantine/events/payments`
- `quarantine/events/inventory`
- `quarantine/events/shipments`
- `quarantine/events/product_updated`

| | |
| --- | --- |
| Contenu | Les messages Kafka refusés pour ce topic, avec leur texte d'origine |
| Une ligne = | Un message refusé |
| Mode | MERGE sur (`topic`, `kafka_partition`, `kafka_offset`) : un message relu par un second lancement n'est pas ajouté deux fois |
| Partition | `ingest_date` |
| Clé | (`topic`, `kafka_partition`, `kafka_offset`) |
| Historique | Tout est gardé. La table n'est créée qu'au premier message refusé du topic |
| Données personnelles | Celles du message d'origine : `customer_id` ou `session_id` pour certains topics, jamais d'email |
| Contrôles possibles | Ceux du topic, décrits dans [staging.md](staging.md) |

| Colonne | Type | Description |
| --- | --- | --- |
| `topic` | string | Topic Kafka |
| `kafka_partition` | int | Partition Kafka |
| `kafka_offset` | long | Offset Kafka |
| `kafka_ts` | timestamp | Heure d'écriture dans Kafka |
| `ingested_at` | timestamp | Heure d'écriture dans raw |
| `value` | string | Le message JSON tel que reçu, pour le rejouer une fois corrigé |
| `reasons` | array&lt;string&gt; | Les contrôles ratés, par exemple `["missing_session_id", "bad_device"]` |
| `ingest_date` | date | Jour UTC de `ingested_at` |

## PostgreSQL : `quarantine/postgres/<schema>/<table>`

Une table par table PostgreSQL, avec les colonnes de la table de staging correspondante plus `reasons` :

| Table | Contrôles possibles |
| --- | --- |
| `quarantine/postgres/orders/customers` | `missing_id`, `missing_email`, `duplicate_key` |
| `quarantine/postgres/orders/orders` | `missing_id`, `duplicate_key`, `missing_customer`, `negative_total` |
| `quarantine/postgres/orders/order_items` | `missing_id`, `duplicate_key`, `quantity_not_positive`, `negative_price` |
| `quarantine/postgres/orders/saga_log` | `missing_id`, `duplicate_key`, `missing_order` |
| `quarantine/postgres/inventory/warehouses` | `missing_id`, `duplicate_key`, `capacity_not_positive` |
| `quarantine/postgres/inventory/stock` | `missing_product_id`, `missing_warehouse_id`, `duplicate_key`, `negative_quantity` |
| `quarantine/postgres/inventory/reservations` | `missing_id`, `duplicate_key`, `quantity_not_positive` |
| `quarantine/postgres/payments/payments` | `missing_id`, `duplicate_key`, `negative_amount` |

| | |
| --- | --- |
| Contenu | Les lignes refusées de la dernière copie de chaque jour |
| Une ligne = | Une ligne de la table source refusée, dans la copie d'un jour |
| Mode | Les jours traités sont réécrits (`replaceWhere` sur `snapshot_date`), comme en staging |
| Partition | `snapshot_date` |
| Historique | Une copie par jour |
| Données personnelles | Comme en staging : la quarantaine des clients n'a jamais l'email ni le nom, seulement `email_hash` |

| Colonne | Type | Description |
| --- | --- | --- |
| *colonnes de la table* | | Les mêmes qu'en staging (voir [staging.md](staging.md) et [raw.md](raw.md)) |
| `_batch_id`, `_extracted_at`, `_source` | | Traçabilité de l'extraction |
| `reasons` | array&lt;string&gt; | Les contrôles ratés |
| `snapshot_date` | date | Jour UTC de la copie |

Les contraintes de PostgreSQL (clés primaires, `CHECK`) empêchent déjà la plupart de ces erreurs à la source : avec les données actuelles, ces tables restent vides. Les contrôles sont là pour le jour où une source change sans prévenir.

## MongoDB : `quarantine/mongo/catalog`

| | |
| --- | --- |
| Contenu | Les documents produits refusés de la dernière copie de chaque jour, avec leur texte JSON complet pour les rejouer une fois corrigés |
| Une ligne = | Un document refusé, dans la copie d'un jour |
| Mode | Les jours traités sont réécrits (`replaceWhere` sur `snapshot_date`), comme en staging |
| Partition | `snapshot_date` |
| Contrôles possibles | Ceux de [`staging/mongo/catalog`](staging.md) : `invalid_json`, `missing_product_id`, `product_id_below_1`, `missing_name`, `missing_category`, `missing_price_cents`, `negative_price`, `bad_status`, `bad_weight_g`, `bad_dpi_max`, `bad_polling_rate_hz`, `bad_buttons`, `duplicate_key` |
| Données personnelles | Aucune |

| Colonne | Type | Description |
| --- | --- | --- |
| `mongo_id` | string | `_id` MongoDB |
| `product_id` | long | Identifiant produit (vide s'il manque) |
| `document` | string | Le document entier en JSON, tel qu'en raw |
| `_batch_id`, `_extracted_at` | | Traçabilité de l'extraction |
| `reasons` | array&lt;string&gt; | Les contrôles ratés |
| `snapshot_date` | date | Jour UTC de la copie |
