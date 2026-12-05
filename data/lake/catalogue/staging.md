# Zone staging

Les données de raw, typées et vérifiées. Une ligne n'entre en staging que si elle passe tous ses contrôles ; sinon elle va en [quarantaine](quarantine.md) avec la liste des contrôles ratés. Plus aucun email ni nom de client à partir d'ici. [Retour au catalogue](README.md)

Toutes les tables de cette zone sont écrites par `raw_to_staging.py` (`make lake-staging`, deuxième job de `make lake`). Par défaut il relit les 2 derniers jours de raw (`LAKE_SINCE_DAYS`) ; `--since AAAA-MM-JJ` permet de tout reprendre depuis une date.

## Événements : ce qui vaut pour les 6 topics

| | |
| --- | --- |
| Écrite par | `raw_to_staging.py`. Chaque topic est lu avec le schéma JSON de son contrat (`contracts/events/`) : le lake suit les contrats sans en recopier les schémas |
| Mode | MERGE sur `event_id` : seuls les événements jamais vus sont ajoutés. Relancer le job n'ajoute rien deux fois |
| Partition | `event_date` |
| Clé | `event_id` |
| Historique | Tout est gardé |
| Doublons | Kafka livre au moins une fois : pour un même `event_id`, on garde la première copie (plus petit `ingested_at`, puis partition, puis offset). Les doublons retirés sont comptés dans `staging/_runs` |

Contrôles communs à tous les topics (nom du contrôle tel qu'il apparaît en quarantaine) :

| Contrôle | Une ligne valide a |
| --- | --- |
| `invalid_json` | un texte JSON lisible |
| `missing_event_id` | un `event_id` |
| `unknown_event_type` | un `event_type` de la liste du contrat |
| `bad_occurred_at` | un `occurred_at` lisible comme date et heure |
| `missing_<champ>` | chaque champ obligatoire du `payload` (selon le contrat) |
| `bad_<champ>` | une valeur de la liste du contrat, pour les champs à liste fermée |
| `<champ>_below_<min>` | une valeur au moins égale au minimum du contrat |

Colonnes communes, avant et après les champs du `payload` propres à chaque topic :

| Colonne | Type | Description |
| --- | --- | --- |
| `event_id` | string | Identifiant unique de l'événement |
| `event_type` | string | Type d'événement (liste fermée par topic) |
| `occurred_at` | timestamp | Heure où l'événement a eu lieu (UTC) |
| `producer` | string | Service ou programme qui l'a émis |
| *champs du payload* | | Voir chaque fiche. Les entiers du contrat deviennent `long`, les listes et objets restent en texte JSON |
| `topic` | string | Topic Kafka d'origine |
| `kafka_partition` | int | Partition Kafka |
| `kafka_offset` | long | Offset Kafka |
| `kafka_ts` | timestamp | Heure d'écriture dans Kafka |
| `ingested_at` | timestamp | Heure d'écriture dans raw |
| `event_date` | date | Jour UTC de `occurred_at` |

## `staging/events/clicks`

| | |
| --- | --- |
| Contenu | La navigation des visiteurs sur la boutique |
| Une ligne = | Un clic : page vue, produit vu, ajout ou retrait du panier, début de paiement |
| Source | Topic `clicks`, contrat `click.json`, envoyé par le générateur |
| Lue par | `staging_to_curated.py` → `curated/sessions` |
| Données personnelles | `customer_id` quand le visiteur est connecté (identifiant, pas d'email) |
| Contrôles | Communs, plus `missing_session_id`, `missing_page`, `bad_device` |
| `event_type` | `page_view`, `product_view`, `add_to_cart`, `remove_from_cart`, `checkout_started` |

| Colonne du payload | Type | Description |
| --- | --- | --- |
| `session_id` | string | Session du visiteur (obligatoire) |
| `customer_id` | long | Client connecté, vide pour un visiteur anonyme |
| `product_id` | long | Produit concerné, vide pour une page sans produit |
| `page` | string | Page visitée (obligatoire) |
| `device` | string | `mobile`, `desktop` ou `tablet` |

## `staging/events/orders`

| | |
| --- | --- |
| Contenu | Les changements d'état des commandes. **Vide tant que le Saga n'existe pas** |
| Une ligne = | Un événement de commande |
| Source | Topic `orders`, contrat `order.json`, publié par le service commandes (Philip) |
| Lue par | Personne pour l'instant (le batch lit les commandes depuis PostgreSQL) |
| Données personnelles | `customer_id` (identifiant) |
| Contrôles | Communs, plus `missing_order_id`, `missing_customer_id`, `missing_status`, `missing_total_cents`, et la règle métier `negative_total` (`total_cents >= 0`) |
| `event_type` | `order_created`, `order_paid`, `order_payment_failed`, `order_cancelled` |

| Colonne du payload | Type | Description |
| --- | --- | --- |
| `order_id` | long | Commande |
| `customer_id` | long | Client |
| `session_id` | string | Session d'où vient la commande, si connue |
| `status` | string | Statut de la commande après l'événement |
| `total_cents` | long | Montant total en centimes |
| `items` | string | Lignes de la commande, en texte JSON |

## `staging/events/payments`

| | |
| --- | --- |
| Contenu | Les résultats des paiements. **Vide tant que le Saga n'existe pas** |
| Une ligne = | Un paiement accepté ou refusé |
| Source | Topic `payments`, contrat `payment.json`, publié par le service paiements (Philip) |
| Lue par | Personne pour l'instant |
| Données personnelles | Aucune |
| Contrôles | Communs, plus `missing_order_id`, `missing_amount_cents`, et la règle métier `negative_amount` (`amount_cents >= 0`) |
| `event_type` | `payment_succeeded`, `payment_failed` |

| Colonne du payload | Type | Description |
| --- | --- | --- |
| `payment_id` | long | Paiement |
| `order_id` | long | Commande |
| `amount_cents` | long | Montant en centimes |
| `failure_reason` | string | Raison du refus, vide si accepté |

## `staging/events/inventory`

| | |
| --- | --- |
| Contenu | Les mouvements de stock. **Vide tant que le Saga n'existe pas** |
| Une ligne = | Un mouvement de stock d'un produit dans un entrepôt |
| Source | Topic `inventory`, contrat `stock_changed.json`, publié par le service stock (Philip) |
| Lue par | Personne pour l'instant (le batch lit le stock depuis PostgreSQL) |
| Données personnelles | Aucune |
| Contrôles | Communs, plus `missing_product_id`, `missing_warehouse_id`, `missing_delta`, `missing_quantity_after`, `quantity_after_below_0` |
| `event_type` | `stock_reserved`, `stock_released`, `stock_committed`, `stock_adjusted` |

| Colonne du payload | Type | Description |
| --- | --- | --- |
| `product_id` | long | Produit |
| `warehouse_id` | long | Entrepôt |
| `delta` | long | Variation du stock (négative pour une sortie) |
| `quantity_after` | long | Stock de la ligne après le mouvement, jamais négatif |
| `order_id` | long | Commande à l'origine du mouvement, vide pour un ajustement |

## `staging/events/shipments`

| | |
| --- | --- |
| Contenu | Les étapes des expéditions |
| Une ligne = | Une étape d'une expédition : préparée, partie, livrée |
| Source | Topic `shipments`, contrat `shipment.json`, envoyé par le générateur |
| Lue par | `staging_to_curated.py` → `curated/shipments` |
| Données personnelles | Aucune |
| Contrôles | Communs, plus `missing_shipment_id`, `missing_order_id`, `missing_warehouse_id`, `missing_units`, `units_below_1` |
| `event_type` | `shipment_prepared`, `shipment_shipped`, `shipment_delivered` |

| Colonne du payload | Type | Description |
| --- | --- | --- |
| `shipment_id` | string | Expédition |
| `order_id` | long | Commande expédiée |
| `warehouse_id` | long | Entrepôt de départ |
| `units` | long | Nombre d'unités, au moins 1 |

## `staging/events/product_updated`

| | |
| --- | --- |
| Contenu | Les modifications du catalogue. **Vide tant que les mutations du catalogue ne sont pas écrites** |
| Une ligne = | Une modification d'un produit |
| Source | Topic `product_updated`, contrat `product_updated.json`, publié par le service catalogue (Philip) |
| Lue par | Personne pour l'instant |
| Données personnelles | Aucune |
| Contrôles | Communs, plus `missing_product_id`, `missing_changed_fields`, et la règle métier `negative_price` (`price_cents` vide ou `>= 0`) |
| `event_type` | `product_updated` |

| Colonne du payload | Type | Description |
| --- | --- | --- |
| `product_id` | long | Produit |
| `changed_fields` | string | Liste des champs modifiés, en texte JSON |
| `price_cents` | long | Nouveau prix en centimes, si le prix a changé |

## Copies PostgreSQL : ce qui vaut pour les 8 tables

| | |
| --- | --- |
| Écrite par | `raw_to_staging.py`. Pour chaque jour, seule la dernière copie de raw est gardée |
| Mode | Les jours traités sont réécrits (`replaceWhere` sur `snapshot_date`) : relancer le job le même jour remplace la copie du jour, sans doublon |
| Partition | `snapshot_date` |
| Clé | La clé de la table source, unique dans une `snapshot_date` |
| Historique | Une copie par jour, tous les jours gardés |
| Contrôles communs | `missing_<clé>` (chaque colonne de la clé est remplie) et `duplicate_key` (la clé n'apparaît qu'une fois dans la copie du jour ; si elle est en double, toutes les lignes concernées vont en quarantaine) |

Colonnes : celles de la table raw correspondante (voir [raw.md](raw.md)), avec `_batch_id`, `_extracted_at`, `_source`, et `ingest_date` renommée en `snapshot_date`. Seule exception : `customers`, ci-dessous.

## `staging/postgres/orders/customers`

| | |
| --- | --- |
| Contenu | Les clients, sans leurs données personnelles |
| Une ligne = | Un client, dans la copie du jour |
| Clé | `id` |
| Lue par | `staging_to_curated.py` → `curated/orders` (pour `customer_hash`) |
| Données personnelles | **Pseudonymisées.** `email` et `name` sont retirés ; `email_hash` = SHA-256(`LAKE_HASH_SALT` + email en minuscules sans espaces). Le même client a toujours le même hash, et le sel empêche de retrouver un email en essayant des adresses connues. Sans sel, le job refuse de traiter cette table |
| Contrôles | `missing_id`, `missing_email`, `duplicate_key` |

| Colonne | Type | Description |
| --- | --- | --- |
| `id` | int | Identifiant du client |
| `user_id` | int | Compte auth relié, vide si jamais connecté |
| `email_hash` | string | Hash salé de l'email (64 caractères hexadécimaux) |
| `_batch_id`, `_extracted_at`, `_source`, `snapshot_date` | | Traçabilité (voir plus haut) |

## `staging/postgres/orders/orders`

| | |
| --- | --- |
| Contenu | Les commandes, contrôlées |
| Clé | `id` |
| Lue par | `staging_to_curated.py` → `curated/orders` (dernière copie seulement) |
| Données personnelles | `customer_id` (identifiant) |
| Contrôles | `missing_id`, `duplicate_key`, `missing_customer` (`customer_id` rempli), `negative_total` (`total_cents >= 0`) |

## `staging/postgres/orders/order_items`

| | |
| --- | --- |
| Contenu | Les lignes de commande, contrôlées |
| Clé | `id` |
| Lue par | `staging_to_curated.py` → `curated/orders` (unités, nombre de lignes) et `curated/order_lines` |
| Données personnelles | Aucune |
| Contrôles | `missing_id`, `duplicate_key`, `quantity_not_positive` (`quantity > 0`), `negative_price` (`unit_price_cents >= 0`) |

## `staging/postgres/orders/saga_log`

| | |
| --- | --- |
| Contenu | Le journal du Saga, contrôlé. Vide tant que le Saga n'est pas écrit |
| Clé | `id` |
| Lue par | Personne pour l'instant ; prévu pour l'analyse du Saga |
| Données personnelles | Aucune |
| Contrôles | `missing_id`, `duplicate_key`, `missing_order` (`order_id` rempli) |

## `staging/postgres/inventory/warehouses`

| | |
| --- | --- |
| Contenu | Les entrepôts, contrôlés |
| Clé | `id` |
| Lue par | `staging_to_curated.py` → `curated/stock_daily` (nom et capacité, jour par jour) |
| Données personnelles | Aucune |
| Contrôles | `missing_id`, `duplicate_key`, `capacity_not_positive` (`capacity_units > 0`) |

## `staging/postgres/inventory/stock`

| | |
| --- | --- |
| Contenu | Le stock par produit et entrepôt, contrôlé, une copie par jour |
| Clé | (`product_id`, `warehouse_id`) |
| Lue par | `staging_to_curated.py` → `curated/stock_daily` (tous les jours) |
| Données personnelles | Aucune |
| Contrôles | `missing_product_id`, `missing_warehouse_id`, `duplicate_key`, `negative_quantity` (`quantity >= 0`) |

## `staging/postgres/inventory/reservations`

| | |
| --- | --- |
| Contenu | Les réservations de stock, contrôlées. Vides tant que le Saga n'est pas écrit |
| Clé | `id` |
| Lue par | Personne pour l'instant ; prévu pour l'analyse du Saga |
| Données personnelles | Aucune |
| Contrôles | `missing_id`, `duplicate_key`, `quantity_not_positive` (`quantity > 0`) |

## `staging/postgres/payments/payments`

| | |
| --- | --- |
| Contenu | Les paiements, contrôlés. Vides tant que les routes de paiement ne sont pas écrites |
| Clé | `id` |
| Lue par | Personne pour l'instant. Les paiements échoués du tableau de bord viennent du statut des commandes (`payment_failed`) |
| Données personnelles | Aucune |
| Contrôles | `missing_id`, `duplicate_key`, `negative_amount` (`amount_cents >= 0`) |

## `staging/mongo/catalog`

| | |
| --- | --- |
| Contenu | Le catalogue produits contrôlé et typé : les champs du validateur MongoDB, les caractéristiques utiles aux analyses en colonnes, les autres gardées en JSON |
| Une ligne = | Un produit, dans la copie du jour |
| Écrite par | `raw_to_staging.py`. Pour chaque jour, seule la dernière copie de raw est gardée |
| Mode | Les jours traités sont réécrits (`replaceWhere` sur `snapshot_date`), comme les copies PostgreSQL |
| Partition | `snapshot_date` |
| Clé | `product_id`, unique dans une `snapshot_date` |
| Lue par | `staging_to_curated.py` → `curated/products` |
| Historique | Une copie par jour, tous les jours gardés |
| Données personnelles | Aucune |
| Contrôles | Ceux du validateur MongoDB : `missing_product_id`, `product_id_below_1`, `missing_name` (vide ou blanc), `missing_category`, `missing_price_cents`, `negative_price`, `bad_status` (`active` ou `inactive`), `duplicate_key`. Plus les caractéristiques typées : `bad_weight_g`, `bad_dpi_max`, `bad_polling_rate_hz`, `bad_buttons` (quand le produit a la caractéristique, c'est un nombre positif). `invalid_json` si le document ne se lit pas. Une caractéristique absente n'est pas une erreur : la colonne est vide |

| Colonne | Type | Description |
| --- | --- | --- |
| `product_id` | long | Identifiant produit |
| `name` | string | Nom |
| `category` | string | Catégorie (`Souris gamer filaire`, `Souris gamer sans fil`) |
| `price_cents` | long | Prix en centimes |
| `status` | string | `active` (en vente) ou `inactive` (archivé) |
| `tags` | array&lt;string&gt; | Mots-clés |
| `description` | string | Description |
| `attributes` | string | Toutes les caractéristiques, en JSON, telles que dans MongoDB |
| `indexed_at` | string | Date d'indexation du produit dans MongoDB (texte ISO) |
| `brand` | string | `attributes.marque` |
| `connection` | string | `attributes.connexion` (`filaire`, `sans fil`) |
| `weight_g` | double | `attributes.poids_g` (entier ou décimal selon les produits) |
| `dpi_max` | long | `attributes.dpi_max` |
| `polling_rate_hz` | long | `attributes.polling_rate_hz` |
| `buttons` | long | `attributes.boutons` |
| `sensor` | string | `attributes.capteur` |
| `sensor_type` | string | `attributes.type_capteur` |
| `grips` | array&lt;string&gt; | `attributes.prise_en_main` (palm, claw, fingertip) |
| `attribute_keys` | array&lt;string&gt; | Les clés de `attributes` présentes pour ce produit, triées : montre la variété du semi-structuré |
| `mongo_id`, `_batch_id`, `_extracted_at`, `_source`, `snapshot_date` | | Traçabilité (voir [raw.md](raw.md)) |

## `staging/_runs`

| | |
| --- | --- |
| Contenu | Le journal des passages en staging : pour chaque table, combien de lignes lues, gardées, mises en quarantaine et retirées comme doublons |
| Une ligne = | Une table de staging traitée lors d'un lancement (15 lignes par lancement quand tout est extrait) |
| Écrite par | `raw_to_staging.py`, ajout à la fin de chaque lancement |
| Partition | Aucune |
| Clé | (`run_id`, `dataset`) |
| Lue par | `data/lake/tools/lake_quality.py` (rapport qualité, voir `docs/qualite-donnees.md`) et `data/lake/tools/lake_perf.py` (débit de chaque table, voir `docs/performance.md`) |
| Historique | Tout est gardé |
| Données personnelles | Aucune |
| Règle | `rows_read` = `rows_valid` + `rows_quarantined` + `duplicates_dropped` |

| Colonne | Type | Description |
| --- | --- | --- |
| `run_id` | string | Lancement (UUID) |
| `run_at` | timestamp | Heure UTC du lancement |
| `dataset` | string | Table traitée, par exemple `events/clicks` ou `postgres/orders/orders` |
| `rows_read` | long | Lignes lues dans raw (pour PostgreSQL : la dernière copie de chaque jour seulement) |
| `rows_valid` | long | Lignes qui passent tous les contrôles, après retrait des doublons du lancement |
| `rows_quarantined` | long | Lignes envoyées en quarantaine |
| `duplicates_dropped` | long | Doublons d'`event_id` retirés dans le lancement (toujours 0 pour PostgreSQL, où un doublon de clé va en quarantaine) |
| `rows_written` | long | Lignes réellement ajoutées à staging : pour les événements, celles que le MERGE a insérées ; pour une copie PostgreSQL ou MongoDB, toute la copie du jour (= `rows_valid`). Vide pour les lancements d'avant le 5 décembre 2026 |
| `seconds` | double | Temps passé sur cette table (lecture de raw, contrôles, écriture en staging et en quarantaine). Vide pour les lancements d'avant le 5 décembre 2026 |

À savoir pour le rapport qualité : comme le job relit 2 jours de raw, un même événement est relu par deux lancements successifs. Le second ne l'ajoute pas (MERGE sur `event_id`) mais le compte quand même dans `rows_valid`. `rows_valid` dit donc « valides parmi les lignes lues » ; les nouvelles lignes ajoutées sont dans `rows_written`.
