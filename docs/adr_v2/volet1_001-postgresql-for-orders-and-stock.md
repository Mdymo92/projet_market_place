# ADR-001 : PostgreSQL pour les commandes, le stock et les paiements
# Volet 1 : SQL & NoSQL
## Contexte

Les commandes, le stock et les paiements ne doivent jamais être incohérents. Par exemple : une commande ne doit pas être payée sans stock, deux clients ne doivent pas acheter la dernière unité, et un paiement refusé doit libérer le stock. Ce sont des relations avec de fortes règles d'intégrité.

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| PostgreSQL | Transactions ACID, foreign keys, contraintes CHECK (stock jamais sous 0), verrous de ligne (`SELECT ... FOR UPDATE`), partitionnement natif, sait stocker et indexer du json, rigueur| Scale surtout verticalement |
| MongoDB | Schéma souple, scaling horizontal | Transactions multi-documents plus lourdes, pas de foreign keys, intégrité laissée au code |
| Cassandra | Très haut débit en écriture | Pas de jointures, pas de transactions, cohérence à terme (BASE) |
| MySQL | grosses docs, rapide pour les lectures simples | moins riches que postgresql, 

## Décision

PostgreSQL 16, un schéma et un rôle par service (`orders`, `inventory`, `payments`, `auth`). Commandes partitionnées par mois sur `created_at`.

## Conséquences

- CAP : on choisit la cohérence plutôt que la disponibilité pour l'argent et le stock (CP sur un seul nœud). Une valeur de stock périmée ferait vendre ce qu'on n'a pas.
- Un service ne lit jamais le schéma d'un autre (vérifié en CI). La cohérence entre services passe par la Saga, pas par une transaction distribuée.
- La primary key des commandes est `(id, created_at)` à cause du partitionnement ; `order_items` et `idempotency_keys` portent `order_created_at`.
- TODO : chiffres EXPLAIN avant/après (db/postgres/explain), durée de backup/restore.
