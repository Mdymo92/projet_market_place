# Zone raw

Les données telles qu'elles sont arrivées. Rien n'y est jamais modifié ni supprimé : chaque écriture ajoute des lignes. C'est la seule zone qui contient l'email et le nom des clients. [Retour au catalogue](README.md)

## `raw/events`

| | |
| --- | --- |
| Contenu | Tous les messages Kafka des topics métier, avec leur texte JSON d'origine |
| Une ligne = | Un message Kafka (un événement), tel que reçu |
| Écrite par | `kafka_to_raw.py`, conteneur `spark-streaming`, toujours allumé. Ajout toutes les 10 s, checkpoint `s3a://checkpoints/kafka_to_raw` : arrêté puis relancé, le job reprend au dernier offset écrit (exactement une fois dans le lake) |
| Partition | `topic`, `ingest_date` |
| Clé | (`topic`, `kafka_partition`, `kafka_offset`) |
| Lue par | `raw_to_staging.py` (les `LAKE_SINCE_DAYS` derniers jours d'`ingest_date`, 2 par défaut) |
| Historique | Tout est gardé |
| Données personnelles | `customer_id` et `session_id` dans le JSON, pas d'email ni de nom |
| Contrôles | Aucun : un message illisible est gardé tel quel, staging le mettra en quarantaine |
| Sources | Topics `clicks`, `orders`, `payments`, `inventory`, `shipments`, `product_updated`. Le topic `alerts` n'est pas copié ici : les alertes sont dans `consumption/alerts` |

| Colonne | Type | Description |
| --- | --- | --- |
| `topic` | string | Topic Kafka d'origine |
| `kafka_partition` | int | Partition Kafka |
| `kafka_offset` | long | Offset dans la partition |
| `kafka_ts` | timestamp | Heure d'écriture dans Kafka |
| `key` | string | Clé du message Kafka |
| `value` | string | Le message JSON complet, jamais modifié (enveloppe `event_id`, `event_type`, `occurred_at`, `producer`, `payload`) |
| `event_id` | string | `event_id` lu dans le JSON, pour retrouver un événement sans tout analyser |
| `ingested_at` | timestamp | Heure d'écriture dans le lake |
| `ingest_date` | date | Jour UTC de `ingested_at` |

## Copies des tables PostgreSQL : ce qui vaut pour les 8 tables

| | |
| --- | --- |
| Écrite par | `batch_postgres_to_raw.py`, `make lake-extract` (premier job de `make lake`). Lecture JDBC avec le rôle en lecture seule `analytics_reader` (ADR-003) |
| Mode | Ajout : chaque lancement ajoute une copie complète de la table, marquée par son `_batch_id` |
| Partition | `ingest_date` |
| Clé | La clé de la table source + `_batch_id` |
| Lue par | `raw_to_staging.py`, qui garde la dernière copie de chaque jour |
| Historique | Toutes les copies sont gardées |
| Pas copiées, exprès | Tout le schéma `auth` (comptes et mots de passe) et `orders.idempotency_keys` (cache technique des relances). `ci/tests/test_lake_jobs.py` le vérifie |

Toutes ces tables ont, en plus des colonnes de la source, les colonnes de traçabilité suivantes :

| Colonne | Type | Description |
| --- | --- | --- |
| `_batch_id` | string | Identifiant (UUID) du lancement d'extraction |
| `_extracted_at` | timestamp | Heure UTC de l'extraction, la même pour toutes les tables d'un lancement |
| `_source` | string | Table d'origine, par exemple `postgres:orders.orders` |
| `ingest_date` | date | Jour UTC de `_extracted_at` |

Les types viennent du pilote JDBC : `integer` et `serial` deviennent `int`, `bigint` et `bigserial` deviennent `long`, `text` devient `string`, `timestamptz` devient `timestamp` (UTC).

## `raw/postgres/orders/customers`

| | |
| --- | --- |
| Contenu | Les clients du service commandes |
| Une ligne = | Un client, dans une copie |
| Source | `orders.customers` (Philip), migrations 0001 et 0002 du service orders |
| Données personnelles | **Oui : `name` et `email` en clair.** C'est la seule table du lake qui les contient. Elles ne sortent jamais de raw |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | int | Identifiant du client |
| `name` | string | Nom (donnée personnelle) |
| `email` | string | Email, unique (donnée personnelle) |
| `user_id` | int | Compte du service auth relié à ce client, vide tant que le client ne s'est pas connecté |

## `raw/postgres/orders/orders`

| | |
| --- | --- |
| Contenu | Les commandes. La table source est partitionnée par mois : lire la table mère lit toutes les partitions |
| Une ligne = | Une commande, dans une copie |
| Source | `orders.orders` (Philip) |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | long | Numéro de commande |
| `customer_id` | int | Client (`orders.customers.id`) |
| `status` | string | `pending`, `paid`, `preparing`, `payment_failed`, `delivered` ou `cancelled` |
| `total_cents` | int | Montant total en centimes |
| `created_at` | timestamp | Heure de création (UTC) |

## `raw/postgres/orders/order_items`

| | |
| --- | --- |
| Contenu | Les lignes des commandes |
| Une ligne = | Un produit d'une commande, dans une copie |
| Source | `orders.order_items` (Philip) |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | long | Identifiant de la ligne |
| `order_id` | long | Commande |
| `order_created_at` | timestamp | Heure de création de la commande (clé de partition de la table source) |
| `product_id` | int | Produit du catalogue (MongoDB) |
| `quantity` | int | Quantité, au moins 1 |
| `unit_price_cents` | int | Prix unitaire au moment de la commande, en centimes |

## `raw/postgres/orders/saga_log`

| | |
| --- | --- |
| Contenu | Le journal des étapes du Saga de commande. Vide tant que le Saga n'est pas écrit |
| Une ligne = | Une étape du Saga pour une commande, dans une copie |
| Source | `orders.saga_log` (Philip) |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | long | Identifiant de l'étape |
| `order_id` | long | Commande |
| `step` | string | `reserve_stock`, `pay`, `release_stock` ou `confirm` |
| `outcome` | string | `ok`, `failed` ou `compensated` |
| `detail` | string | Précision libre, peut être vide |
| `at` | timestamp | Heure de l'étape (UTC) |

## `raw/postgres/inventory/warehouses`

| | |
| --- | --- |
| Contenu | Les entrepôts et leur capacité (3 aujourd'hui : Paris Nord - Gonesse, Lyon Saint-Priest, Marseille Vitrolles) |
| Une ligne = | Un entrepôt, dans une copie |
| Source | `inventory.warehouses` (Philip) |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | int | Identifiant de l'entrepôt |
| `name` | string | Nom, unique |
| `capacity_units` | int | Nombre d'unités que l'entrepôt peut stocker |

## `raw/postgres/inventory/stock`

| | |
| --- | --- |
| Contenu | Le stock de chaque produit dans chaque entrepôt, au moment de l'extraction |
| Une ligne = | Un produit dans un entrepôt, dans une copie (594 lignes par copie avec les données de démo) |
| Source | `inventory.stock` (Philip) |
| Clé | (`product_id`, `warehouse_id`) + `_batch_id` |

| Colonne | Type | Description |
| --- | --- | --- |
| `product_id` | int | Produit du catalogue |
| `warehouse_id` | int | Entrepôt |
| `quantity` | int | Unités en stock, jamais négatif |
| `updated_at` | timestamp | Dernière modification de la ligne (UTC) |

## `raw/postgres/inventory/reservations`

| | |
| --- | --- |
| Contenu | Les réservations de stock faites par le Saga. Vide tant que le Saga n'est pas écrit |
| Une ligne = | Une réservation d'un produit pour une commande, dans une copie |
| Source | `inventory.reservations` (Philip) |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | long | Identifiant de la réservation |
| `order_id` | long | Commande |
| `product_id` | int | Produit |
| `warehouse_id` | int | Entrepôt |
| `quantity` | int | Quantité réservée, au moins 1 |
| `status` | string | `reserved`, `committed` ou `released` |
| `idempotency_key` | string | Clé d'idempotence de la demande, unique |
| `created_at` | timestamp | Création (UTC) |
| `updated_at` | timestamp | Dernier changement de statut (UTC) |

## `raw/postgres/payments/payments`

| | |
| --- | --- |
| Contenu | Les paiements simulés. Vide tant que les routes de paiement ne sont pas écrites |
| Une ligne = | Une tentative de paiement, dans une copie |
| Source | `payments.payments` (Philip) |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | int | Identifiant du paiement |
| `order_id` | long | Commande |
| `amount_cents` | int | Montant en centimes |
| `status` | string | `succeeded`, `failed` ou `refunded` |
| `failure_reason` | string | Raison du refus, vide si accepté |
| `idempotency_key` | string | Clé d'idempotence, unique |
| `created_at` | timestamp | Heure du paiement (UTC) |

## `raw/postgres/_runs`

| | |
| --- | --- |
| Contenu | Le journal des extractions : combien de lignes chaque table a donné, en combien de temps, et si elle a échoué |
| Une ligne = | Une table extraite lors d'un lancement (8 lignes par lancement) |
| Écrite par | `batch_postgres_to_raw.py`, ajout à la fin de chaque lancement, même si une table a échoué |
| Partition | Aucune |
| Clé | (`batch_id`, `schema`, `table`) |
| Lue par | `data/lake/tools/lake_perf.py` (débit de chaque extraction, voir `docs/performance.md`) ; le rapport qualité s'en servira |
| Historique | Tout est gardé |
| Données personnelles | Aucune |

| Colonne | Type | Description |
| --- | --- | --- |
| `batch_id` | string | Lancement, le même que `_batch_id` dans les copies |
| `extracted_at` | timestamp | Heure UTC du lancement |
| `schema` | string | Schéma PostgreSQL |
| `table` | string | Table |
| `rows` | long | Lignes écrites dans le lake pour ce lancement, comptées dans le lake lui-même |
| `seconds` | double | Durée de l'extraction de la table |
| `status` | string | `ok`, ou `failed: <erreur>` (le job finit alors en erreur, sans arrêter les autres tables) |

## `raw/mongo/catalog`

| | |
| --- | --- |
| Contenu | Le catalogue produits de MongoDB (collection `market.catalog`), document par document, tel qu'il a été lu |
| Une ligne = | Un document produit, dans une copie |
| Source | `market.catalog` (Philip), validateur `$jsonSchema` de `services/catalog-service/mongo/01_catalog.js` |
| Écrite par | `batch_mongo_to_raw.py`, `make lake-extract-catalog` (deuxième job de `make lake`). Lecture par le connecteur MongoDB Spark (10.4) avec l'utilisateur en lecture seule `analytics_reader` (rôle `read` sur la base `market`, `services/catalog-service/mongo/02_analytics_reader.js`) |
| Mode | Ajout : chaque lancement ajoute une copie complète de la collection, marquée par son `_batch_id` |
| Partition | `ingest_date` |
| Clé | (`product_id`, `_batch_id`) |
| Lue par | `raw_to_staging.py`, qui garde la dernière copie de chaque jour |
| Historique | Toutes les copies sont gardées : on peut retrouver le prix ou les caractéristiques d'un produit à n'importe quelle date d'extraction |
| Pas copiée, exprès | La collection `counters` (compteur technique des `product_id`) |
| Données personnelles | Aucune |
| Pourquoi du JSON | Les caractéristiques (`attributes`) changent d'une souris à l'autre : pas de câble sur une souris sans fil, un poids entier ou décimal, des clés absentes. Garder le document entier en texte JSON veut dire que le schéma de la table raw ne change jamais quand un produit reçoit une nouvelle caractéristique, et que rien n'est perdu. La structure n'est lue qu'en staging |

| Colonne | Type | Description |
| --- | --- | --- |
| `mongo_id` | string | `_id` MongoDB (ObjectId en hexadécimal) |
| `product_id` | long | Identifiant produit, le lien avec PostgreSQL (`order_items`, `stock`) |
| `document` | string | Le document entier en JSON (sans `_id`) : `name`, `category`, `price_cents`, `status`, `tags`, `description`, `attributes` imbriqués, `indexed_at` |
| `_batch_id` | string | Identifiant (UUID) du lancement d'extraction |
| `_extracted_at` | timestamp | Heure UTC de l'extraction |
| `_source` | string | `mongo:market.catalog` |
| `ingest_date` | date | Jour UTC de `_extracted_at` |

## `raw/mongo/_runs`

| | |
| --- | --- |
| Contenu | Le journal des extractions MongoDB : combien de documents, en combien de temps, et si l'extraction a échoué |
| Une ligne = | Une collection extraite lors d'un lancement |
| Écrite par | `batch_mongo_to_raw.py`, ajout à la fin de chaque lancement, même en cas d'échec |
| Partition | Aucune |
| Clé | (`batch_id`, `collection`) |
| Lue par | `data/lake/tools/lake_perf.py` (débit de l'extraction, voir `docs/performance.md`) ; le rapport qualité s'en servira |
| Historique | Tout est gardé |
| Données personnelles | Aucune |

| Colonne | Type | Description |
| --- | --- | --- |
| `batch_id` | string | Lancement, le même que `_batch_id` dans `raw/mongo/catalog` |
| `extracted_at` | timestamp | Heure UTC du lancement |
| `database` | string | Base MongoDB (`market`) |
| `collection` | string | Collection (`catalog`) |
| `rows` | long | Documents écrits dans le lake pour ce lancement, comptés dans le lake lui-même |
| `seconds` | double | Durée de l'extraction |
| `status` | string | `ok`, ou `failed: <erreur>` (le job finit alors en erreur) |
