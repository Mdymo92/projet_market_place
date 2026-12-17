# ADR-011 : Écarts au schéma de données de référence

- Statut : acceptée
- Date : 2026-12-17
- Responsable : Ilyes

## Contexte

Le sujet donne un schéma de référence (volet 1) : PostgreSQL avec les schémas `orders` (customers, orders, order_items), `inventory` (stock, warehouses), `payments` (payments) et `auth` (users, roles, user_roles), plus la collection MongoDB `catalog`. Il précise que l'équipe peut l'adapter à condition d'expliquer ses choix dans un ADR.

Toutes les tables et toutes les colonnes du schéma de référence existent, avec les mêmes noms. Les écarts sont des colonnes et des tables ajoutées, et deux types d'identifiant élargis. Cet ADR les liste et dit pourquoi chacun existe. Les tables sont créées par les migrations Alembic de chaque service (`services/*/alembic/versions/`) et par `services/catalog-service/mongo/01_catalog.js`.

## Solutions possibles

| Solution | Pour | Contre |
| --- | --- | --- |
| Garder le schéma de référence à l'identique | Aucun écart à expliquer | Impossible de partitionner les commandes, de garantir l'idempotence, de publier les événements sans perte ou de suivre le Saga, alors que le sujet demande tout cela |
| Ajouter seulement ce que les exigences du sujet imposent, sans rien retirer | Le schéma de référence reste lisible tel quel dans le nôtre ; chaque ajout se rattache à une exigence | Plus de tables à documenter |

## Décision

On garde toutes les tables et colonnes du schéma de référence, et on ajoute seulement ce qu'une exigence du sujet rend nécessaire. Les écarts sont les suivants.

### Schéma `orders` (service Commandes)

| Écart | Pourquoi |
| --- | --- |
| `orders.id` en `bigint` (séquence) au lieu de `serial` | Le sujet demande de découper les grosses tables, et les commandes sont la table qui grossit le plus : `bigint` évite la limite de 2,1 milliards d'identifiants |
| Clé primaire `orders (id, created_at)` au lieu de `id` seul | La table est partitionnée par mois sur `created_at`, et PostgreSQL exige que la clé de partition fasse partie de la clé primaire (voir aussi ADR-001) |
| `order_items.order_id` en `bigint` et colonne `order_created_at` ajoutée | La clé étrangère vers `orders` doit viser toute la clé primaire `(id, created_at)` |
| `order_items.id` en `bigserial` | Même raison de volume que les commandes |
| `customers.user_id` ajouté (unique, sans clé étrangère) | Relie un client de la boutique à son compte `auth.users`, pour qu'un client ne lise que ses propres commandes (RBAC, voir `docs/rbac.md`). Pas de clé étrangère, car `auth` est un autre schéma |
| `orders.status` limité par un `CHECK` (`pending`, `paid`, `preparing`, `payment_failed`, `delivered`, `cancelled`) | Le sujet demande des contrôles sur les données ; `pending` est l'état pendant le Saga, avant le paiement |
| Table `idempotency_keys` | Une même commande envoyée deux fois (même clé `Idempotency-Key`) n'est créée qu'une fois |
| Table `saga_log` | Garde chaque étape du Saga (réserver, payer, rendre le stock, confirmer) et son résultat ; l'onglet Commandes l'affiche |
| Table `outbox` | Les événements Kafka sont écrits dans la même transaction que la commande, puis envoyés par un relais (ADR-008) |

### Schéma `payments` (service Paiement)

| Écart | Pourquoi |
| --- | --- |
| `order_id` en `bigint` | Suit le type de `orders.id` |
| `idempotency_key` (unique) | Le sujet demande un `POST /payments` idempotent : rejouer la demande renvoie le même paiement au lieu d'encaisser deux fois |
| `failure_reason` | Dit pourquoi un paiement est refusé (par exemple au-dessus de 200 €) ; sert à l'alerte des paiements refusés |
| `status` limité par un `CHECK` (`succeeded`, `failed`, `refunded`) | Contrôle sur les données |
| Table `outbox` | Comme pour les commandes (ADR-008) |

### Schéma `inventory` (service Stock)

| Écart | Pourquoi |
| --- | --- |
| Clé primaire `stock (product_id, warehouse_id)` au lieu de `product_id` seul | Avec `product_id` seul, un produit ne pourrait être stocké que dans un seul entrepôt, ce qui contredit la relation N vers 1 entre `stock` et `warehouses` du schéma de référence. Nous avons 3 entrepôts |
| `stock.updated_at` | Date de la dernière modification du stock, pour savoir si une valeur est récente |
| `CHECK (quantity >= 0)` | Le stock ne peut pas passer sous zéro, même si deux commandes prennent la dernière unité en même temps |
| Table `reservations` | Le Saga réserve le stock, puis le confirme ou le rend. Chaque réservation porte une clé d'idempotence, pour qu'une même demande ne réserve qu'une fois |
| Table `outbox` | Comme pour les commandes (ADR-008) |

### Schéma `auth` (service Auth, bonus)

| Écart | Pourquoi |
| --- | --- |
| `users.name` | Nom affiché du client de la boutique, saisi à l'inscription |
| Table `refresh_tokens` | Renouveler le JWT sans redemander le mot de passe ; seul le hash du jeton est stocké |
| Table `service_accounts` | Le sujet demande que les services qui s'appellent entre eux utilisent un compte technique avec sa propre clé d'API et un rôle limité ; seul le hash de la clé est stocké |
| Table `access_log` | Prévue pour garder les refus 401 et 403, mais pas alimentée aujourd'hui : chaque service écrit ses refus dans ses logs (qui, quoi, quand), lus dans Loki |

### MongoDB, collection `catalog`

| Écart | Pourquoi |
| --- | --- |
| Champs `description` et `tags` (facultatifs) | `description` sert à la recherche plein texte (index texte sur `name` et `description`) ; `tags` sert à la boutique pour reconnaître certaines caractéristiques, par exemple « sans fil » |
| Champ `indexed_at` (facultatif) | Date de la dernière écriture du produit |
| Tableau `outbox` dans le document, le temps de l'envoi | MongoDB tourne sans replica set, donc sans transaction sur plusieurs documents : l'événement est écrit dans le produit par la même mise à jour, puis retiré une fois envoyé à Kafka (ADR-002) |
| Collection `counters` | Attribue le prochain `product_id` de façon atomique (`$inc`) |

`product_id` et `price_cents` restent des entiers, comme dans le schéma de référence et dans PostgreSQL.

## Conséquences

- Le schéma de référence reste lisible tel quel : aucune table ni colonne n'a été renommée ou retirée.
- Les tables ajoutées servent toutes une exigence du sujet : partitionnement, idempotence, Saga, événements sans perte, comptes techniques.
- Le lac lit aussi ces colonnes (`analytics_reader`, ADR-003) : leurs fiches sont dans `data/lake/catalogue/`.
- Limite : `access_log` existe sans être alimentée. Si on veut un historique des refus interrogeable en SQL, il faudra que les services l'écrivent, ou la supprimer.
