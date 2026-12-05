# Performance des pipelines

Ce que l'on mesure, comment, quel objectif on s'est fixé et ce que la dernière mesure a donné. Toutes les valeurs viennent de mesures faites par la plateforme elle-même (journaux des jobs, tables du lake, smoke test), jamais d'estimations.

Critères de la grille couverts : 25 (techniques d'intégration et de staging qui atteignent des objectifs de performance), 27 (accès rapide aux données), 28 (indicateurs qui mesurent la performance du transfert de données). Voir aussi 8 (KPIs de performance définis et suivis).

## 1. Les indicateurs

| # | Indicateur | Définition | Où il est mesuré | Objectif | Dernière mesure |
| --- | --- | --- | --- | --- | --- |
| I1 | Durée de la chaîne batch | Temps de `make lake` (5 jobs), démarrage des conteneurs et de Spark compris | Smoke test, section « Performance of the pipelines » | < 15 min | 6 min 2 s |
| I2 | Débit par table | Lignes traitées par seconde, pour chaque extraction et chaque table de staging | `raw/postgres/_runs`, `raw/mongo/_runs`, `staging/_runs` (colonne `seconds`), journal de chaque job (`… in 1.2s (250 rows/s)`) | Suivi, pas de seuil : il sert à repérer une régression d'un lancement à l'autre | 213 lignes/s pour les clics (3 361 lignes en 15,8 s) |
| I3 | Latence événement → Kafka | `kafka_ts - occurred_at`, moyenne et maximum par minute | `consumption/realtime_kpis` (`avg_ingest_latency_ms`, `max_ingest_latency_ms`) | < 1 s | max 0 à 2 ms |
| I4 | Latence événement → alerte | `detected_at - at` pour chaque alerte | `consumption/alerts` (`latency_ms`) | saturation < 10 s ; pic de commandes ≈ 1 min ; panier abandonné ≈ 4 min | 0 s ; 37 à 62 s ; 262 à 278 s (médianes) |
| I5 | Temps de réponse de l'API | Médiane et 95e centile de 20 appels à travers Kong | Smoke test ; en continu : Prometheus `http_request_duration_seconds` (Grafana, tableau « platform health », p95 par service) | médiane < 300 ms pour `/v1/dashboard/summary` | 2 ms |
| I6 | Fraîcheur | Âge de la donnée affichée : `data_as_of` / `computed_at` pour le batch, fenêtre de la minute pour le temps réel | Réponse de `/v1/dashboard/summary` ; `data/lake/tools/lake_perf.py` | batch : le dernier `make lake` ; temps réel : ≤ 10 s (déclencheur Spark) | `data_as_of` renvoyé par l'API à chaque appel |
| I7 | Débit Kafka et retard des consommateurs | Messages par seconde par topic, retard (`lag`) par groupe | Prometheus via kafka-exporter (Grafana) | lag qui revient à 0 après un pic | suivi en direct |

**Pourquoi ces objectifs.** Le batch tourne une fois par jour pour l'analyste : 15 minutes laissent une large marge sur un poste de développement. Les alertes de saturation sont actionnables tout de suite, d'où 10 s. Un pic de commandes ne peut être vu qu'une fois la minute remplie (fenêtre d'une minute), et un panier n'est « abandonné » qu'après 2 minutes sans activité plus 2 minutes de watermark : ces latences sont voulues, pas subies (voir `data/README.md`). 300 ms est le seuil sous lequel un tableau de bord paraît immédiat.

**Note sur I3.** La moyenne mesurée est de −1 ms : `occurred_at` est écrit à la microseconde par le générateur, `kafka_ts` est arrondi à la milliseconde par Kafka. Une latence réelle inférieure à 1 ms tombe donc sous la résolution de la mesure. Le maximum (2 ms) est la valeur utile.

## 2. Ce qui rend l'intégration et le staging rapides (critère 25)

| Technique | Où | Effet |
| --- | --- | --- |
| Fenêtre incrémentale | `raw_to_staging.py` ne relit que les 2 derniers jours de raw (`LAKE_SINCE_DAYS`, ou `--since`) | Le temps de staging dépend du volume du jour, pas de tout l'historique |
| Élagage des partitions | raw partitionné par `ingest_date`, staging par `event_date` / `snapshot_date` | Le filtre sur la date ne lit que les dossiers utiles |
| MERGE en insertion seule | Événements : Delta `MERGE … WHEN NOT MATCHED INSERT` sur `event_id` | Relancer un job ne réécrit rien et n'ajoute aucun doublon |
| Réécriture par jour | Copies PostgreSQL et MongoDB : `replaceWhere` sur `snapshot_date` | Seuls les jours traités sont réécrits |
| Schémas connus d'avance | Événements lus avec le schéma de leur contrat (`contracts/events/`), pas d'inférence | Pas de passe supplémentaire sur les données pour deviner les types |
| Mise en cache | `cache()` sur chaque DataFrame relu (comptage puis écriture) | Une seule lecture de raw par table |
| Lecture JDBC par paquets | `fetchsize=5000` | Les lignes arrivent en flux, sans tout charger dans le driver |
| Peu de partitions de shuffle | `spark.sql.shuffle.partitions 4` | Évite 200 petites tâches pour quelques milliers de lignes |
| Document Mongo gardé en JSON en raw | `batch_mongo_to_raw.py` | Le schéma de la table raw ne change jamais ; le typage n'a lieu qu'une fois, en staging |
| Streaming seulement où l'attente coûte | `kafka_to_raw` et `streaming_alerts` déclenchés toutes les 10 s ; le reste en batch | Les ressources vont aux alertes, pas aux tableaux qui changent une fois par jour |

## 3. Ce qui rend l'accès aux données rapide (critère 27)

- **Une table par besoin.** La zone consumption contient des agrégats déjà calculés (KPIs du jour, commandes par heure, top 10, ventes par catégorie et marque) : l'API lit quelques dizaines de lignes, jamais les commandes une par une.
- **Partition par jour.** Toutes les tables de consumption sont partitionnées par `day`, la question posée par chaque écran.
- **Pas de Spark pour lire.** La Dashboard API lit Delta avec `deltalake` (delta-rs, en Rust) : pas de JVM, pas de démarrage de Spark à chaque requête.
- **Cache dans l'API.** Une table batch est relue au plus toutes les 30 s (elle ne change qu'au prochain `make lake`), les deux tables du temps réel toutes les 5 s.
- **Push plutôt que polling pour les alertes.** Les alertes arrivent dans le navigateur par Server-Sent Events, directement depuis Kafka.
- **Données vivantes à la source.** Le stock en direct vient de l'API Stock (PostgreSQL indexé), pas du lake.

## 4. Dernière mesure

Mesuré par le smoke test sur GitHub Actions (machine standard `ubuntu-latest`), le 5 décembre 2026 (PR 16), sur une base neuve : 60 commandes, 87 lignes de commande, 594 lignes de stock, 50 clients, 198 produits, 3 361 clics et 221 expéditions du générateur. Les valeurs du temps réel sont celles de deux passages (PR 15 et PR 16). **81/81 contrôles réussis.**

| Mesure | Valeur | Objectif | Respecté |
| --- | --- | --- | --- |
| Chaîne batch complète (I1) | 362 s (6 min 2 s) | < 15 min | oui |
| Latence événement → Kafka (I3) | max 0 à 2 ms (moyenne −1 ms, voir la note) | < 1 s | oui |
| Alerte de saturation (I4) | 0 s (médiane) | < 10 s | oui |
| Alerte de pic de commandes (I4) | 37 à 62 s (médiane) | ≈ 1 min | oui |
| Alerte de panier abandonné (I4) | 262 à 278 s (médiane, 40 à 90 alertes) | ≈ 4 min | oui |
| `GET /v1/dashboard/summary` (I5, lake) | médiane 2 ms, p95 3 ms | médiane < 300 ms | oui |

**Durée de chaque job (I1)**, démarrage du conteneur et de Spark compris :

| Job | Durée | Dont traitement des tables |
| --- | --- | --- |
| `batch_postgres_to_raw` | 71 s | 50 s pour 8 tables (dont 21 s pour la première : ouverture de la connexion JDBC) |
| `batch_mongo_to_raw` | 38 s | 22 s pour 198 documents (inférence du schéma par le connecteur comprise) |
| `raw_to_staging` | 99 s | 77 s pour 15 jeux de données |
| `staging_to_curated` | 74 s | 21 s pour 6 tables |
| `curated_to_consumption` | 80 s | 35 s pour 5 tables |
| **Total** | **362 s** | |

À ces volumes, **le démarrage coûte plus que le traitement** : chaque job lance un conteneur, une JVM et une session Spark (environ 20 à 50 s), et la première table de chaque job paie aussi le démarrage des exécuteurs. C'est pour cela que le débit par table reste faible (11 à 213 lignes/s) : il mesure surtout le coût fixe d'une écriture Delta (journal, fichiers Parquet, commit), qui ne grandit presque pas avec le volume. Les clics, la plus grosse table, montrent le débit le plus élevé.

**Temps de réponse à travers Kong (I5)**, 20 appels chacun :

| Route | Source | Médiane | p95 |
| --- | --- | --- | --- |
| `GET /v1/dashboard/summary` | lake (consumption) | 2 ms | 3 ms |
| `GET /v1/dashboard/top-products` | lake | 3 ms | 8 ms |
| `GET /v1/dashboard/hourly-orders` | lake | 3 ms | 3 ms |
| `GET /v1/dashboard/warehouses` | API Stock, en direct (PostgreSQL) | 8 ms | 10 ms |
| `POST /graphql` (20 produits) | MongoDB | 5 ms | 8 ms |

Ces temps incluent le cache de l'API (30 s pour une table batch) : sur 20 appels rapprochés, seul le premier lit les fichiers Delta sur MinIO. C'est le cas normal d'un tableau de bord que plusieurs personnes regardent, et le p95 montre que même ce premier appel reste rapide.

Le détail par table (I2) est imprimé dans la section « Performance of the pipelines » du journal du smoke test.

## 5. Reproduire la mesure

Sur la stack locale, après `make lake` (ou les commandes `docker compose` équivalentes sous Windows, voir `data/README.md`) :

```powershell
Get-Content data/lake/tools/lake_perf.py | docker compose exec -T dashboard-api python -
```

Le script imprime, à partir des tables du lake : le débit de chaque extraction et de chaque table de staging (dernier lancement et médiane des 10 derniers), les latences du temps réel sur 24 h, et la fraîcheur de chaque table de consumption. Le smoke test complet (`make smoke`, ou `ci/smoke-test.ps1` sous Windows) refait toutes les mesures et vérifie les objectifs I1 et I5.

## 6. Limites et passage à l'échelle

- **Volumes de démonstration.** Quelques milliers de lignes : le temps de la chaîne batch est surtout le démarrage des conteneurs et de Spark (JVM, résolution des paquets), pas le traitement. Les débits (I2) sont donc des minima, pas des capacités.
- **Spark en local.** `local[2]` et 2 Go par conteneur. Pour grossir : un cluster Spark (même code, `spark.master` change), plus de partitions de shuffle, des exécuteurs plus gros.
- **Curated et consumption sont réécrites en entier** à chaque lancement : simple et sûr pour ces volumes. À plus grande échelle, on ne recalculerait que les jours touchés (`replaceWhere` sur la date, comme en staging).
- **Entretien Delta.** Pas encore de `OPTIMIZE` ni de `VACUUM` : les petits fichiers s'accumulent dans raw à chaque micro-batch de 10 s. Une tâche quotidienne de compactage serait la prochaine étape.
- **Le pic de commandes** dépend de la fenêtre d'une minute : une fenêtre glissante de 10 s le verrait plus tôt, au prix de 6 fois plus d'état à garder.
