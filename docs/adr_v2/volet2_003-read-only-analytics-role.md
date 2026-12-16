# ADR-003 : Un rôle analytics en lecture seule sur les schémas métier
# Volet 2 : Data Lake
## Contexte

La règle est « un service ne lit jamais les tables d'un autre service ». L'extraction batch Spark vers le lake doit lire en masse les commandes, le stock et les paiements (le volet 2 exige une ingestion batch).

## Options

| Option | Points forts | Points faibles |
| --- | --- | --- |
| Appeler l'API de chaque service | Respecte entièrement la règle | Extraire des millions de lignes en batch via REST est lent |
| CDC (Debezium) vers Kafka | Propre, temps réel | Un composant de plus à faire tourner et à expliquer |
| Rôle en lecture seule `analytics_reader` | Simple, rapide, aucune écriture possible, pas d'accès à `auth` | L'analytics dépend de la structure interne des tables |

## Décision

Un rôle `analytics_reader` avec `SELECT` seulement sur `orders`, `inventory` et `payments`, jamais sur `auth`, utilisé **uniquement** par deux jobs de la plateforme data : l'extraction batch Spark JDBC vers la zone raw, et le snapshot au démarrage du stock et de la capacité des entrepôts dans `spark-alerts`. Ce sont des jobs de la plateforme data, pas des services. La dashboard API lit le stock restant via la Stock API, comme le demande l'énoncé ; les services gardent une isolation stricte.

## Conséquences

- Un changement de schéma dans un service peut casser un job batch : couvert par les contrôles qualité de la zone staging.
- Aucun service applicatif n'utilise ce rôle : les services gardent une isolation stricte (vérifié par la CI).
- Architecture cible : CDC (Debezium lit le log PostgreSQL vers Kafka). Le lake n'aurait alors qu'une seule entrée (Kafka vers raw) et ne dépendrait plus de la structure des tables. Pas construit pour le prototype : un composant de plus à faire tourner et à expliquer, pour un gain invisible sur les volumes de la démo. Expliqué dans `docs/architecture/justification.md` (Spark batch).
