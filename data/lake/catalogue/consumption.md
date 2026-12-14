# Zone consumption

Une table par besoin du tableau de bord. La Dashboard API les lit avec `deltalake` (sans Spark) : une table qui n'existe pas encore se lit comme vide, et le tableau de bord affiche des zéros au lieu d'une erreur. [Retour au catalogue](README.md)

Six tables viennent du batch (`curated_to_consumption.py`, `make lake-consumption`, dernier job de `make lake`, réécrites entièrement à chaque lancement), deux du temps réel (`streaming_alerts.py`, conteneur `spark-alerts`, toujours allumé, MERGE toutes les 10 s). Responsable : Ilyes.

## `consumption/kpis_daily`

| | |
| --- | --- |
| Contenu | Les indicateurs du jour : commandes, chiffre d'affaires, panier moyen, paiements échoués, rupture de stock, sessions, passage en caisse, paniers abandonnés |
| Une ligne = | Un jour de Paris |
| Sources | `curated/orders`, `curated/stock_daily`, `curated/sessions` (jointure complète sur le jour : un jour avec des visites mais sans commande apparaît, avec 0 commande) |
| Écrite par | `curated_to_consumption.py`, réécriture complète |
| Partition | `day` |
| Clé | `day` |
| Lue par | `GET /v1/dashboard/summary` et `/daily` (onglet 1 : KPI du jour, chiffre d'affaires sur 7 jours) ; le test complet compare ses totaux à PostgreSQL |
| Données personnelles | Aucune |
| Contrôle | À chaque test complet, la somme de `orders`, `orders_placed` et `revenue_cents` est égale à celle de PostgreSQL |

| Colonne | Type | Description |
| --- | --- | --- |
| `day` | date | Jour de Paris |
| `orders` | long | Commandes qui rapportent (`paid`, `preparing`, `delivered`) |
| `orders_placed` | long | Toutes les commandes créées ce jour, payées ou non |
| `revenue_cents` | long | Chiffre d'affaires en centimes (commandes qui rapportent) |
| `average_basket_cents` | long | `revenue_cents` / `orders`, arrondi ; 0 sans commande |
| `failed_payments` | long | Commandes au statut `payment_failed` |
| `stockout_rate` | double | Part des lignes produit × entrepôt à 0 unité ce jour-là (entre 0 et 1) ; vide si aucune photo du stock ce jour |
| `sessions` | long | Sessions commencées ce jour ; vide sans clics |
| `conversion_rate` | double | Sessions qui ont commencé un paiement / sessions. Affiché « Passage en caisse » dans l'onglet 1 : ce n'est pas un taux de commandes payées |
| `abandoned_carts` | long | Sessions avec un ajout au panier et sans début de paiement |
| `computed_at` | timestamp | Heure du calcul (UTC) : dit à quel point le chiffre est frais (`data_as_of` dans l'API) |

## `consumption/orders_hourly`

| | |
| --- | --- |
| Contenu | Commandes et chiffre d'affaires heure par heure |
| Une ligne = | Une heure de Paris qui a au moins une commande |
| Sources | `curated/orders` |
| Écrite par | `curated_to_consumption.py`, réécriture complète |
| Partition | `day` |
| Clé | `hour` |
| Lue par | `GET /v1/dashboard/hourly-orders` (onglet 1 : graphique des commandes par heure, les heures sans commande sont complétées par des zéros dans l'API) |
| Données personnelles | Aucune |

| Colonne | Type | Description |
| --- | --- | --- |
| `hour` | timestamp | Heure de Paris, tronquée à l'heure (heure murale, pas UTC) |
| `day` | date | Jour de Paris |
| `orders` | long | Commandes qui rapportent |
| `revenue_cents` | long | Chiffre d'affaires en centimes |

## `consumption/warehouse_fill_daily`

| | |
| --- | --- |
| Contenu | Remplissage de chaque entrepôt par jour et unités expédiées |
| Une ligne = | Un entrepôt, un jour |
| Sources | `curated/stock_daily`, `curated/shipments` (étapes `shipped` seulement) |
| Écrite par | `curated_to_consumption.py`, réécriture complète |
| Partition | `day` |
| Clé | (`day`, `warehouse_id`) |
| Lue par | `GET /v1/dashboard/warehouses` (onglet 4), pour `units_shipped` seulement : le remplissage affiché vient en direct de l'API Stock |
| Données personnelles | Aucune |
| Règles | Presque saturé au-delà de 90 %, la même règle que le service stock. Le `day` du stock est le jour de l'extraction (UTC), celui des expéditions un jour de Paris : un écart possible entre minuit et 1 h (2 h l'été) |

| Colonne | Type | Description |
| --- | --- | --- |
| `day` | date | Jour |
| `warehouse_id` | long | Entrepôt |
| `warehouse` | string | Nom de l'entrepôt |
| `units` | long | Unités stockées |
| `capacity_units` | long | Capacité |
| `fill_rate` | double | `units` / `capacity_units` |
| `near_saturation` | boolean | Vrai si `fill_rate` > 0,9 |
| `units_shipped` | long | Unités parties de l'entrepôt ce jour (0 sans expédition) |

## `consumption/top_products_daily`

| | |
| --- | --- |
| Contenu | Les 10 produits qui ont rapporté le plus dans la journée |
| Une ligne = | Un produit classé, un jour (10 lignes au plus par jour) |
| Sources | `curated/order_lines` (commandes qui rapportent seulement), nom, catégorie et marque depuis `curated/products` (MongoDB) |
| Écrite par | `curated_to_consumption.py`, réécriture complète |
| Partition | `day` |
| Clé | (`day`, `rank`) |
| Lue par | `GET /v1/dashboard/top-products` (onglet 1), qui ajoute le nom du produit depuis le catalogue |
| Données personnelles | Aucune |
| Règles | Classement par chiffre d'affaires, puis par unités, puis par `product_id` en cas d'égalité : le classement ne change pas d'un lancement à l'autre |

| Colonne | Type | Description |
| --- | --- | --- |
| `day` | date | Jour de Paris |
| `product_id` | long | Produit du catalogue |
| `units` | long | Unités vendues |
| `revenue_cents` | long | Chiffre d'affaires du produit en centimes |
| `rank` | int | Rang, de 1 à 10 |
| `product_name` | string | Nom du produit dans le catalogue (vide si le produit n'y est pas, ou si le catalogue n'a pas encore été extrait) |
| `category` | string | Catégorie du produit (idem) |
| `brand` | string | Marque du produit (idem) |

## `consumption/sales_by_category_daily`

| | |
| --- | --- |
| Contenu | Ventes par jour, catégorie et marque : les lignes de commande de PostgreSQL croisées avec le catalogue MongoDB |
| Une ligne = | Une catégorie et une marque, un jour |
| Sources | `curated/order_lines` (commandes qui rapportent seulement) jointes à `curated/products` sur `product_id` |
| Écrite par | `curated_to_consumption.py`, réécriture complète ; pas construite tant que `curated/products` n'existe pas |
| Partition | `day` |
| Clé | (`day`, `category`, `brand`) |
| Lue par | Analyses multidimensionnelles (jour × catégorie × marque) ; pas encore de route d'API |
| Données personnelles | Aucune |
| Règles | Jointure gauche : une ligne vendue dont le produit n'est pas dans le catalogue garde sa place sous la catégorie et la marque `inconnu`, donc le total du chiffre d'affaires est le même que dans `top_products_daily`. Le job affiche le nombre de produits vendus absents de MongoDB (contrôle d'intégrité entre les deux sources, puisqu'il n'y a pas de clé étrangère entre elles) |

| Colonne | Type | Description |
| --- | --- | --- |
| `day` | date | Jour de Paris |
| `category` | string | Catégorie du catalogue, ou `inconnu` |
| `brand` | string | Marque du catalogue, ou `inconnu` |
| `orders` | long | Commandes distinctes qui contiennent au moins un produit de ce groupe |
| `products` | long | Produits distincts vendus |
| `units` | long | Unités vendues |
| `revenue_cents` | long | Chiffre d'affaires en centimes |

## `consumption/product_similarity`

| | |
| --- | --- |
| Contenu | Les « souris similaires » : pour chaque produit, les 6 produits en vente qui lui ressemblent le plus, avec un score et ses raisons |
| Une ligne = | Un produit et une souris proposée (6 lignes au plus par produit) |
| Sources | `curated/products` (caractéristiques, MongoDB), `curated/session_products` (vues dans une même visite, Kafka), `curated/order_lines` (achats dans une même commande payée, PostgreSQL), sur les 30 derniers jours |
| Écrite par | `curated_to_consumption.py`, réécriture complète ; pas construite tant que `curated/products` n'existe pas. Sans clics ni commandes, les caractéristiques seules classent les souris |
| Partition | `day` (jour du calcul : une seule partition) |
| Clé | (`product_id`, `rank`) |
| Lue par | `GET /v1/dashboard/products/{id}/similar` (onglet 3, section « Souris similaires » de la fiche produit, clients compris) |
| Données personnelles | Aucune |
| Règles | `score` = 60 % `spec_score` + 25 % `view_score` + 15 % `purchase_score`, entre 0 et 1. Un couple vu ou acheté ensemble moins de 2 fois est du hasard et ne compte pas. Un produit archivé n'est jamais proposé ; l'API retire aussi ceux archivés depuis le calcul. Détail et justification : `docs/recommandations.md` |

| Colonne | Type | Description |
| --- | --- | --- |
| `day` | date | Jour de Paris du calcul |
| `product_id` | long | Produit regardé |
| `rank` | int | Rang de la proposition, de 1 à 6 |
| `similar_product_id` | long | Souris proposée (toujours active au moment du calcul) |
| `similar_name` | string | Son nom dans le catalogue |
| `similar_brand` | string | Sa marque |
| `similar_price_cents` | long | Son prix en centimes |
| `score` | double | Score final, entre 0 et 1 |
| `spec_score` | double | Proximité des caractéristiques (poids, marque, connexion, prise en main, prix, DPI, polling), moyenne pondérée de celles que les deux produits ont |
| `view_score` | double | Vues ensemble : cosinus (sessions communes / √(sessions A × sessions B)), ramené à 1 pour le meilleur couple du produit |
| `purchase_score` | double | Achats ensemble, même calcul sur les commandes payées |
| `co_views` | long | Sessions qui ont regardé les deux produits |
| `co_purchases` | long | Commandes payées qui contiennent les deux |
| `reasons` | array&lt;string&gt; | Raisons montrées au client : « même marque », « même connexion », « poids proche », « même prise en main », « prix proche », « vues ensemble dans N sessions », « achetées ensemble N fois » |
| `computed_at` | timestamp | Heure du calcul (UTC), `data_as_of` dans l'API |

## `consumption/realtime_kpis`

| | |
| --- | --- |
| Contenu | Les indicateurs minute par minute, calculés directement depuis Kafka, et la latence d'arrivée des événements |
| Une ligne = | Une minute (fenêtre fixe d'une minute sur l'heure de l'événement) |
| Sources | Topics Kafka `clicks`, `orders`, `payments`, `inventory`, lus avec les schémas des contrats |
| Écrite par | `streaming_alerts.py`, conteneur `spark-alerts`. Toutes les 10 s, les minutes encore ouvertes sont mises à jour (MERGE sur `window_start`). Un événement en retard de moins de 2 min compte dans sa minute ; au-delà, il est ignoré |
| Partition | `day` |
| Clé | `window_start` |
| Lue par | `GET /v1/dashboard/realtime` (onglet 1 : KPI par minute), relue toutes les 5 s ; sert aussi aux alertes `order_spike` et `payment_failure` |
| Historique | Tout est gardé depuis le premier démarrage du job |
| Données personnelles | Aucune |

| Colonne | Type | Description |
| --- | --- | --- |
| `window_start` | timestamp | Début de la minute (UTC) |
| `window_end` | timestamp | Fin de la minute (UTC) |
| `product_views` | long | Produits vus |
| `add_to_cart` | long | Ajouts au panier |
| `checkouts` | long | Débuts de paiement |
| `orders` | long | Commandes créées (`order_created`) ; 0 tant que le Saga n'existe pas |
| `revenue_cents` | long | Montant des commandes payées (`order_paid`) ; 0 tant que le Saga n'existe pas |
| `payments` | long | Paiements reçus |
| `payments_failed` | long | Paiements refusés |
| `events` | long | Tous les événements de la minute |
| `avg_ingest_latency_ms` | double | Délai moyen entre l'événement et son écriture dans Kafka, en ms |
| `max_ingest_latency_ms` | double | Délai maximal, en ms |
| `day` | date | Jour UTC de `window_start` |

## `consumption/alerts`

| | |
| --- | --- |
| Contenu | L'historique des alertes : pic de commandes, paiements échoués, panier abandonné, stock bas, entrepôt plein |
| Une ligne = | Une alerte |
| Sources | Topics Kafka `clicks`, `orders`, `payments`, `inventory`, plus une photo du stock par entrepôt lue dans PostgreSQL au démarrage (rôle `analytics_reader`) |
| Écrite par | `streaming_alerts.py`. Une alerte jamais vue est d'abord publiée sur le topic Kafka `alerts` (contrat `alert.json`), puis ajoutée ici (append) : une alerte n'est jamais gardée sans avoir été publiée. Les `alert_id` déjà gardés sont lus une fois au démarrage et tenus en mémoire par le job. Table compactée (`OPTIMIZE`) au démarrage du job puis tous les 100 ajouts |
| Partition | `day` |
| Clé | `alert_id`, fixe pour une même situation (type + objet + moment) : rejouer les mêmes événements ne crée pas de seconde alerte |
| Lue par | `GET /v1/dashboard/alerts` (onglets 1 et 4 : historique, rechargé après une coupure du flux). Le flux en direct `/alerts/stream` lit le topic Kafka, pas cette table |
| Historique | Tout est gardé |
| Données personnelles | Pour `abandoned_cart` : `customer_id` et `session_id` dans `message` et `context` (identifiants, pas d'email) |

| Colonne | Type | Description |
| --- | --- | --- |
| `alert_id` | string | Identifiant fixe, par exemple `order_spike:2026-12-04T10:15` ou `low_stock:<produit>:<entrepôt>:<heure>` |
| `type` | string | `order_spike`, `payment_failure`, `abandoned_cart`, `low_stock`, `warehouse_saturation` |
| `severity` | string | `info`, `warning` ou `critical` |
| `message` | string | Message en français, affiché tel quel dans l'interface |
| `at` | timestamp | Moment de la situation (début de la minute, dernier clic de la session, heure du mouvement de stock) en UTC |
| `window_start` | timestamp | Début de la fenêtre concernée, vide pour les alertes de stock |
| `window_end` | timestamp | Fin de la fenêtre concernée, vide pour les alertes de stock |
| `context` | string | Détails en texte JSON (seuil, compte, entrepôt, produit, client...) |
| `detected_at` | timestamp | Moment où Spark a détecté l'alerte (UTC) |
| `latency_ms` | double | `detected_at` − `at`, en ms : la latence de détection mesurée |
| `day` | date | Jour UTC de `at` |

| Type | Déclenchement | Gravité | Une alerte au plus par |
| --- | --- | --- | --- |
| `order_spike` | débuts de paiement + commandes dans une minute > 200 (`ORDER_SPIKE_PER_MIN`) | `critical` au-delà de 400, sinon `warning` | minute |
| `payment_failure` | plus de 20 % de paiements refusés dans une minute, au moins 5 paiements | `critical` au-delà de 50 %, sinon `warning` | minute |
| `abandoned_cart` | client connecté, ajout au panier, aucun début de paiement, 2 min sans activité | `info` | session |
| `low_stock` | un mouvement laisse une ligne produit × entrepôt à 5 unités ou moins (`LOW_STOCK_THRESHOLD`) | `critical` à 0, sinon `warning` | produit, entrepôt et heure |
| `warehouse_saturation` | stock / capacité > 90 % | `critical` au-delà de 98 %, sinon `warning` | entrepôt et jour |
