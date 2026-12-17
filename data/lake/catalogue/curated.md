# Zone curated

Les entités métier, propres et jointes, prêtes à être agrégées. Les règles métier s'appliquent ici : quelles commandes rapportent de l'argent, quel jour de Paris compte, ce qu'est un panier abandonné. [Retour au catalogue](README.md)

| | |
| --- | --- |
| Écrites par | `staging_to_curated.py` (`make lake-curated`, troisième job de `make lake`) |
| Mode | Réécriture complète de chaque table à chaque lancement, à partir de staging (petits volumes) |
| Responsable | équipe data |
| Si une source manque | Sans les copies PostgreSQL en staging, le job s'arrête en erreur. Sans clics, sans expéditions ou sans catalogue MongoDB, `sessions` et `session_products`, `shipments` ou `products` ne sont simplement pas construites |

## `curated/orders`

| | |
| --- | --- |
| Contenu | Les commandes dans leur état actuel, avec le client pseudonymisé et le nombre d'unités |
| Une ligne = | Une commande |
| Sources | Dernière copie de `staging/postgres/orders/orders`, `order_items` et `customers` |
| Partition | `order_date` |
| Clé | `order_id` |
| Lue par | `curated_to_consumption.py` → `consumption/kpis_daily`, `consumption/orders_hourly` ; `curated/order_lines` |
| Historique | Une seule version : l'état des commandes à la dernière extraction. L'historique des copies reste en staging |
| Données personnelles | `customer_id` et `customer_hash` (pseudonymes) |
| Règles | Une commande compte dans le chiffre d'affaires (`is_revenue`) si elle est `paid`, `preparing` ou `delivered` ; `pending`, `payment_failed` et `cancelled` ne rapportent rien. Le jour et l'heure sont ceux de Paris : une commande à 23 h 30 UTC le 30 compte le 1er |

| Colonne | Type | Description |
| --- | --- | --- |
| `order_id` | long | Numéro de commande |
| `customer_id` | long | Client |
| `customer_hash` | string | `email_hash` du client (vide si le client n'est pas dans la copie) |
| `status` | string | Statut de la commande |
| `is_revenue` | boolean | Vrai si la commande compte dans le chiffre d'affaires |
| `total_cents` | long | Montant total en centimes |
| `line_count` | int | Nombre de lignes de la commande (0 si aucune) |
| `units` | long | Nombre total d'unités commandées |
| `created_at` | timestamp | Heure de création (UTC) |
| `order_hour` | timestamp | Heure de Paris de la création, tronquée à l'heure (heure murale, pas UTC) |
| `order_date` | date | Jour de Paris de la création |

## `curated/order_lines`

| | |
| --- | --- |
| Contenu | Les lignes de commande avec leur montant et le statut de leur commande |
| Une ligne = | Un produit d'une commande |
| Sources | Dernière copie de `staging/postgres/orders/order_items`, jointe à `curated/orders` |
| Partition | `order_date` |
| Clé | (`order_id`, `product_id`) n'est pas garanti unique ; l'identifiant de ligne source n'est pas gardé |
| Lue par | `curated_to_consumption.py` → `consumption/top_products_daily` |
| Historique | État à la dernière extraction |
| Données personnelles | Aucune |
| Règles | Une ligne dont la commande est introuvable est laissée de côté (ne devrait pas arriver : clé étrangère dans PostgreSQL) |

| Colonne | Type | Description |
| --- | --- | --- |
| `order_id` | long | Commande |
| `product_id` | long | Produit du catalogue |
| `quantity` | long | Quantité |
| `unit_price_cents` | long | Prix unitaire en centimes |
| `line_cents` | long | `quantity` × `unit_price_cents` |
| `status` | string | Statut de la commande |
| `is_revenue` | boolean | Vrai si la commande compte dans le chiffre d'affaires |
| `order_date` | date | Jour de Paris de la commande |

## `curated/stock_daily`

| | |
| --- | --- |
| Contenu | L'historique du stock : pour chaque jour extrait, le stock de chaque produit dans chaque entrepôt, avec le nom et la capacité de l'entrepôt ce jour-là |
| Une ligne = | Un produit dans un entrepôt, un jour |
| Sources | Toutes les copies de `staging/postgres/inventory/stock` et `warehouses`, jointes jour par jour |
| Partition | `snapshot_date` |
| Clé | (`snapshot_date`, `product_id`, `warehouse_id`) |
| Lue par | `curated_to_consumption.py` → `consumption/kpis_daily` (taux de rupture), `consumption/warehouse_fill_daily` |
| Historique | Tous les jours présents en staging |
| Données personnelles | Aucune |
| Règles | Le jour est celui de l'extraction (UTC), pas un jour de Paris : la photo du stock est prise une fois par jour |

| Colonne | Type | Description |
| --- | --- | --- |
| `snapshot_date` | date | Jour de la copie |
| `product_id` | long | Produit |
| `warehouse_id` | long | Entrepôt |
| `warehouse_name` | string | Nom de l'entrepôt ce jour-là |
| `quantity` | long | Unités en stock |
| `capacity_units` | long | Capacité de l'entrepôt ce jour-là |

## `curated/sessions`

| | |
| --- | --- |
| Contenu | Les visites de la boutique, résumées à partir des clics |
| Une ligne = | Une session de visiteur (`session_id`) |
| Sources | `staging/events/clicks` (tous les jours) |
| Partition | `session_date` |
| Clé | `session_id` |
| Lue par | `curated_to_consumption.py` → `consumption/kpis_daily` (sessions, passages en caisse, paniers abandonnés) |
| Historique | Toutes les sessions présentes en staging |
| Données personnelles | `customer_id` si le visiteur était connecté |
| Règles | Panier abandonné = au moins un ajout au panier et aucun début de paiement. Ici, tous les visiteurs comptent, connectés ou non, et une session est tout ce qui porte le même `session_id`. L'alerte temps réel `abandoned_cart` est plus stricte : clients connectés seulement, et 2 min sans activité |

| Colonne | Type | Description |
| --- | --- | --- |
| `session_id` | string | Session |
| `customer_id` | long | Client connecté, vide pour un visiteur anonyme |
| `device` | string | Appareil (`mobile`, `desktop`, `tablet`) |
| `started_at` | timestamp | Premier clic (UTC) |
| `ended_at` | timestamp | Dernier clic (UTC) |
| `product_views` | int | Nombre de produits vus |
| `add_to_cart` | int | Nombre d'ajouts au panier |
| `checkout_started` | boolean | Vrai si le visiteur a commencé un paiement |
| `abandoned_cart` | boolean | Vrai si ajout au panier sans début de paiement |
| `session_date` | date | Jour de Paris du premier clic |

## `curated/session_products`

| | |
| --- | --- |
| Contenu | Les produits qu'un visiteur a regardés ou mis au panier dans une même visite : le « panier de consultation » qui sert aux souris similaires |
| Une ligne = | Une session et un produit |
| Sources | `staging/events/clicks`, événements `product_view` et `add_to_cart` qui portent un `product_id` |
| Partition | `session_date` |
| Clé | (`session_id`, `product_id`) |
| Lue par | `curated_to_consumption.py` → `consumption/product_similarity` (vues ensemble) |
| Historique | Toutes les sessions présentes en staging ; le job de recommandation ne garde que les 30 derniers jours |
| Données personnelles | Aucune : pas de `customer_id`, seulement l'identifiant de session |
| Règles | Un retrait du panier ne compte pas comme un intérêt. Plusieurs vues du même produit dans la session font une seule ligne (`views` les compte) |

| Colonne | Type | Description |
| --- | --- | --- |
| `session_id` | string | Session |
| `product_id` | long | Produit regardé ou mis au panier |
| `views` | int | Nombre de clics sur ce produit dans la session (vues et ajouts) |
| `added_to_cart` | boolean | Vrai si le produit a été mis au panier |
| `first_seen_at` | timestamp | Premier clic sur ce produit (UTC) |
| `session_date` | date | Jour de Paris de ce premier clic |

## `curated/shipments`

| | |
| --- | --- |
| Contenu | Les étapes des expéditions |
| Une ligne = | Une étape d'une expédition (un événement) |
| Sources | `staging/events/shipments` (tous les jours) |
| Partition | `shipment_date` |
| Clé | Aucune garantie : une expédition a une ligne par étape, et l'`event_id` n'est pas gardé |
| Lue par | `curated_to_consumption.py` → `consumption/warehouse_fill_daily` (unités expédiées) |
| Historique | Toutes les étapes présentes en staging |
| Données personnelles | Aucune |

| Colonne | Type | Description |
| --- | --- | --- |
| `shipment_id` | string | Expédition |
| `order_id` | long | Commande |
| `warehouse_id` | long | Entrepôt de départ |
| `step` | string | `prepared`, `shipped` ou `delivered` (le `event_type` sans le préfixe `shipment_`) |
| `units` | long | Unités |
| `occurred_at` | timestamp | Heure de l'étape (UTC) |
| `shipment_date` | date | Jour de Paris de l'étape |

## `curated/products`

| | |
| --- | --- |
| Contenu | Le catalogue produits dans son état actuel : la dimension produit du lake, venue de MongoDB |
| Une ligne = | Un produit |
| Sources | Dernière copie de `staging/mongo/catalog` |
| Partition | `snapshot_date` (une seule partition : la dernière copie) |
| Clé | `product_id` |
| Lue par | `curated_to_consumption.py` → `consumption/sales_by_category_daily`, les noms de `consumption/top_products_daily` et les caractéristiques comparées dans `consumption/product_similarity` |
| Historique | Une seule version. L'historique des prix et des caractéristiques reste en staging (une copie par jour) et en raw (une copie par lancement) |
| Données personnelles | Aucune |
| Règles | `is_active` est vrai pour un produit `active` ; un produit archivé (`inactive`) reste dans la table pour que les ventes passées gardent leur catégorie |

| Colonne | Type | Description |
| --- | --- | --- |
| `product_id` | long | Identifiant produit, le lien avec `curated/order_lines` et `curated/stock_daily` |
| `name`, `category`, `brand`, `connection` | string | Nom, catégorie, marque, filaire ou sans fil |
| `price_cents` | long | Prix actuel en centimes |
| `status` | string | `active` ou `inactive` |
| `is_active` | boolean | Vrai si le produit est en vente |
| `weight_g` | double | Poids en grammes (vide si inconnu) |
| `dpi_max`, `polling_rate_hz`, `buttons` | long | Caractéristiques techniques (vides si inconnues) |
| `sensor`, `sensor_type` | string | Capteur et type de capteur |
| `grips` | array&lt;string&gt; | Prises en main |
| `tags` | array&lt;string&gt; | Mots-clés |
| `attributes` | string | Toutes les caractéristiques en JSON |
| `attribute_keys` | array&lt;string&gt; | Les clés présentes dans `attributes` |
| `snapshot_date` | date | Jour UTC de la copie utilisée |
