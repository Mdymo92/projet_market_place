# Performance des pipelines

Ce que l'on mesure, comment, quel objectif on s'est fixé et ce que la dernière mesure a donné. Toutes les valeurs viennent de mesures faites par la plateforme elle-même (journaux des jobs, tables du lake, smoke test), jamais d'estimations.

Critères de la grille couverts : 25 (techniques d'intégration et de staging qui atteignent des objectifs de performance), 27 (accès rapide aux données), 28 (indicateurs qui mesurent la performance du transfert de données), 4 (tests de charge qui confirment l'intégrité et la performance des bases, section 7) et 12 (résilience aux pannes testée, section 8). 8 et 28 aussi pour le suivi en direct (KPIs définis une fois, suivis dans Grafana et l'onglet 5, section 9).

## 1. Les indicateurs

| # | Indicateur | Définition | Où il est mesuré | Objectif | Dernière mesure |
| --- | --- | --- | --- | --- | --- |
| I1 | Durée de la chaîne batch | Temps de `make lake` (5 jobs), démarrage des conteneurs et de Spark compris | Smoke test, section « Performance of the pipelines » | < 15 min | 6 min 2 s |
| I2 | Débit par table | Lignes traitées par seconde, pour chaque extraction et chaque table de staging | `raw/postgres/_runs`, `raw/mongo/_runs`, `staging/_runs` (colonne `seconds`), journal de chaque job (`… in 1.2s (250 rows/s)`) | Suivi, pas de seuil : il sert à repérer une régression d'un lancement à l'autre | 213 lignes/s pour les clics (3 361 lignes en 15,8 s) |
| I3 | Latence événement → Kafka | `kafka_ts - occurred_at`, moyenne et maximum par minute | `consumption/realtime_kpis` (`avg_ingest_latency_ms`, `max_ingest_latency_ms`) | < 1 s | max 0 à 2 ms |
| I4 | Latence événement → alerte | `detected_at - at` pour chaque alerte | `consumption/alerts` (`latency_ms`) | saturation < 10 s ; pic de commandes ≈ 1 min ; panier abandonné ≈ 4 min | 0 s ; 37 à 62 s ; 262 à 278 s (médianes) |
| I5 | Temps de réponse de l'API | Médiane et 95e centile de 20 appels à travers Kong | Smoke test ; en continu : Prometheus (Grafana « KPIs de performance » et onglet 5, section 9) | médiane < 300 ms pour `/v1/dashboard/summary` | 2 ms |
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
- **Entretien Delta.** `consumption/alerts` est compactée (`OPTIMIZE`) par le job temps réel, au démarrage puis tous les 100 ajouts : avant, ses ~1 500 petits fichiers étaient relus à chaque sauvegarde d'alertes, les micro-batchs duraient 40 à 85 s au lieu de 10 s et le retard Kafka dépassait 100 s sur le PC. Pas encore de `OPTIMIZE` ni de `VACUUM` sur raw, où les petits fichiers s'accumulent à chaque micro-batch de 10 s : une tâche quotidienne de compactage serait la prochaine étape.
- **Le pic de commandes** dépend de la fenêtre d'une minute : une fenêtre glissante de 10 s le verrait plus tôt, au prix de 6 fois plus d'état à garder.

## 7. Test de charge des bases et du Saga (critère 4)

**But.** Vérifier sous charge deux choses à la fois : que les bases restent justes (aucune vente sans stock, aucun double paiement, aucune commande perdue à mi-chemin) et qu'elles restent rapides.

**Comment.** `make load` (sous Windows : `bash ci/load/run.sh` depuis Git Bash, ou les commandes de ce script une par une) lance k6 (`ci/load/orders.js`, conteneur `k6` du profil `load`) pendant 60 s, trois scénarios en même temps :

| Scénario | Charge | Ce qu'il éprouve |
| --- | --- | --- |
| `orders` | 25 commandes par seconde, directement sur le service commandes | Le Saga complet : catalogue, 3 tables PostgreSQL du service commandes, réservation (verrous `FOR UPDATE`), paiement, confirmation, outbox. 60 % de paniers ordinaires, 25 % de paniers au-delà de 200 € (paiement refusé, donc compensation), 15 % d'une unité du **produit chaud**, dont le stock est ramené à 60 unités juste avant : plus de 200 acheteurs se disputent les dernières unités. 5 % des commandes sont renvoyées avec la même clé d'idempotence. |
| `reads` | 20 lectures par seconde | Liste des commandes (PostgreSQL, table partitionnée) et stock d'un produit, pendant les écritures |
| `quota` | 1 300 appels en quelques secondes à travers Kong | La limite de 600 appels par minute de la passerelle répond bien 429. Kong compte par minute d'horloge : une rafale à cheval sur deux minutes est coupée en deux, d'où plus du double du quota (avec 700, un passage du smoke test n'a reçu aucun 429 : au plus 378 appels tombaient dans la même minute) |

Les commandes passent à côté de Kong exprès : son quota de 600 appels par minute est une protection (testée par le scénario `quota`), pas la capacité qu'on veut mesurer.

**Contrôles d'intégrité après la charge** (`ci/load/integrity.sql`, lu par l'administrateur de la base ; les services, eux, ne lisent jamais le schéma d'un autre) :

| # | Règle | Résultat |
| --- | --- | --- |
| 01 | Aucune commande restée `pending` | 0 |
| 02 | Commande payée = exactement un paiement réussi, du montant de la commande | 0 |
| 03 | Commande payée = toutes ses unités confirmées, rien de réservé ou libéré | 0 |
| 04 | Paiement refusé = un paiement refusé et toutes les unités remises en stock (compensation) | 0 |
| 05 | Commande annulée faute de stock = ni réservation ni paiement | 0 |
| 06 | Jamais deux paiements pour une commande (idempotence) | 0 |
| 07 | Aucune réservation ni paiement pour une commande inexistante | 0 |
| 08 | Aucune ligne de stock négative | 0 |
| 09 | Produit chaud : stock restant + unités vendues = stock de départ (rien de survendu) | 0 |
| 10 | Un événement `order_created` et un seul événement final par commande | 0 |
| 11 | Tous les événements publiés dans Kafka (outbox vide) | 0 |

**Les contrôles détectent vraiment une erreur.** On a retiré le `FOR UPDATE` de la réservation et relancé 120 commandes simultanées sur un produit à 20 unités : 22 commandes payées, la règle 09 a trouvé 2 unités survendues. Avec le verrou : 20 payées, 0 écart.

**Dernière mesure** (smoke test de la PR 18, GitHub Actions, machine `ubuntu-latest`, toute la plateforme sur la même machine, traces OpenTelemetry actives ; **112/112 contrôles réussis**) :

| Mesure | 12 commandes/s pendant 60 s (rythme du Black Friday) | 25 commandes/s pendant 60 s (recherche de la limite) |
| --- | --- | --- |
| Commandes traitées | 720 : 480 payées, 187 paiements refusés, 53 refusées faute de stock | 1 425 : 884 payées, 405 refusées, 136 faute de stock |
| `POST /v1/orders`, Saga complet | médiane 91 ms, p95 1,5 s, p99 2,2 s (sans traces : médiane 32 ms, p95 72 ms) | médiane 2,0 s, p95 5,4 s : saturation |
| Lectures pendant la charge | p95 < 500 ms (seuil tenu) | seuil de 300 ms dépassé |
| Réponses inattendues (5xx, statut faux, rejeu différent) | 0 (34 rejeux, même commande à chaque fois) | 0 |
| Quota de Kong (700 appels en quelques secondes) | 600 passent, 100 reçoivent 429 | |
| Règles d'intégrité | **0 violation sur 11** | **0 violation sur 11** |
| Événements publiés dans Kafka après la charge | tous (outbox vide) | tous (outbox vide) |

**Même test sur un poste de développement** (portable Windows, Docker Desktop, toute la plateforme lancée avec les profils data, obs et ui ; `bash ci/load/run.sh`, 6 décembre 2026) :

| Mesure | 12 commandes/s pendant 60 s |
| --- | --- |
| Commandes traitées | 721 : 486 payées, 174 paiements refusés, 61 refusées faute de stock |
| `POST /v1/orders`, Saga complet | médiane 65 ms, p95 129 ms, p99 200 ms, max 284 ms |
| Réponses inattendues | 0 (28 rejeux, même commande à chaque fois) |
| Quota de Kong (700 appels) | 600 passent, 100 reçoivent 429 |
| Règles d'intégrité | **0 violation sur 11** |

La médiane est la même que sur GitHub ; la queue (p95) est 10 fois plus courte, ce qui confirme que les secondes mesurées en CI viennent de la machine partagée et non du Saga.

**Seuils du test.** k6 échoue si une réponse est inattendue, si plus de 1 % des requêtes échouent, si le produit chaud n'est pas épuisé ou si le quota de Kong ne renvoie aucun 429 ; le script SQL échoue sur la moindre violation d'intégrité. Pour la latence, `make load` exige un p95 sous 1 s pour les commandes et sous 500 ms pour les lectures (le portable fait 129 ms). Le smoke test, sur la machine GitHub partagée, n'attrape que les blocages (10 s et 5 s, comme les commandes figées à 60 s qu'on a eues avant le correctif du pool de connexions) : avec le même code, le p95 des commandes y a varié de 0,3 à 5,2 s d'un passage à l'autre (médiane de 64 à 369 ms), selon ce que Spark et les autres conteneurs font au même moment sur ses 4 cœurs. La latence se juge donc sur une machine dédiée (`make load`), pas en CI. L'alerte `payment_failure` de Spark arrive 30 s à 3 min après la charge sur cette machine (le smoke test l'attend 5 min).

**Lecture.** À 12 commandes par seconde (43 000 par heure, bien au-delà du volume réel de la boutique), le Saga complet (catalogue, 3 bases, 5 appels entre services) répond en 91 ms en médiane (32 ms quand les traces sont coupées : chaque requête produit une dizaine de spans). À 25 par seconde, la machine GitHub (4 cœurs pour toute la plateforme : Spark, Kafka, MongoDB, PostgreSQL, Kong, 6 services, observabilité) sature et les temps montent à plusieurs secondes, **mais aucune donnée n'est fausse** : c'est la propriété qu'on veut d'un système transactionnel, ralentir plutôt que vendre ce qu'il n'a pas. Pour aller plus loin : plusieurs instances du service commandes derrière Kong (la reprise et l'outbox le permettent déjà : statut final écrit une seule fois, événements dédupliqués par `event_id`) et un PostgreSQL sur sa propre machine.

**Deux défauts trouvés par la charge, corrigés avant la mesure.**
- Les routes du service commandes sont asynchrones mais la base est lue en synchrone : une requête qui attendait le service de stock gardait sa connexion. À 10 requêtes en attente, le pool était vide et la 11e bloquait toute la boucle d'événements pendant 30 s. Le service rend maintenant la connexion avant chaque appel à un autre service (`release_connection()`) : 120 commandes simultanées passent en 1,6 s en local.
- Le même défaut existait sur les lectures : 700 listes de commandes envoyées d'un coup par Kong ont figé le service (chaque requête gardait sa connexion jusqu'à l'envoi de sa réponse). Corrigé de la même façon : 700 lectures simultanées en 2,5 s en local.
- Le disjoncteur ne se refermait jamais une fois ouvert (voir section 8).
- Les traces n'arrivaient pas dans Jaeger, pour aucun service : l'instrumentation OpenTelemetry importe `pkg_resources`, absent de l'image `python:3.12-slim`, et l'erreur était journalisée comme « opentelemetry not installed ». Corrigé (setuptools épinglé, message qui nomme l'import manquant) ; le smoke test vérifie maintenant les spans du Saga dans Jaeger.

## 8. Résilience aux pannes, testée (critère 12)

Le smoke test arrête de vrais conteneurs pendant des commandes :

| Panne injectée | Comportement attendu | Mesuré |
| --- | --- | --- |
| Service de paiement arrêté | La commande répond 503 vite (pas d'attente sans fin), reste `pending` avec l'étape en échec dans sa trace, le stock reste réservé. Au redémarrage, la tâche de reprise du service commandes termine le Saga sans que le client renvoie quoi que ce soit, avec un seul paiement. | 503 en 0,8 s ; commande `paid` 10 s après le redémarrage, un seul paiement |
| Kafka arrêté | Les commandes passent quand même (Kafka n'est pas sur le chemin de la requête) ; leurs événements attendent dans l'outbox et partent dès que Kafka revient. | commande `paid` (201) pendant la panne ; outbox vide 6 s après le retour de Kafka |

**Comment le Saga tient une panne.**
- Chaque appel est idempotent (clé `<clé de la commande>:reserve` pour le stock, `:pay` pour le paiement) : rejouer le Saga ne réserve ni ne débite deux fois.
- Le statut final n'est écrit que si la commande est encore `pending` (`UPDATE … WHERE status = 'pending'`), avec son événement dans la même transaction : deux reprises simultanées ne publient pas deux fois.
- La tâche de reprise relance toutes les 5 s les commandes `pending` depuis plus de 15 s ; un Saga repris saute les étapes déjà faites et sa trace ne note une panne qu'une fois.
- Disjoncteur par dépendance : après 5 échecs, il répond tout de suite pendant 30 s, puis laisse passer un appel d'essai. **Défaut trouvé par ce test :** `pybreaker` ne quitte l'état ouvert qu'à l'intérieur de `call()`, et notre client testait l'état avant d'appeler : une fois ouvert, le disjoncteur ne se refermait jamais, même service revenu. Corrigé dans le kit commun (donc dans tous les services), avec un test.

**Panne d'une instance du service commandes.** Testée à part, sous charge et à travers Kong (arrêt propre puis plantage, `make failover`) : voir `docs/haute-disponibilite.md`.

**Panne d'un broker Kafka (sur 3).** Les commandes passent et leurs événements partent sans attendre son retour ; il se resynchronise en 11 s (`make kafka-failover`) : voir `docs/haute-disponibilite.md`, section 5.

**Limite.** Si le paiement reste en panne longtemps, la commande garde son stock réservé jusqu'au retour du service. En production on ajouterait un délai maximum : passé ce délai, libérer le stock et annuler, avec remboursement si le paiement était en fait passé.

## 9. Suivi en direct : onglet 5 et Grafana (critères 8 et 28)

Les sections 4 et 7 mesurent la plateforme à un instant (smoke test, test de charge). Cette section décrit comment les mêmes indicateurs sont **suivis en continu**, pendant que la plateforme tourne.

**Une seule définition.** Chaque KPI est une règle d'enregistrement Prometheus dans `observability/prometheus/kpis.yml`, recalculée toutes les 5 s. Trois lecteurs s'en servent, sans réécrire le calcul : le tableau Grafana « Market · KPIs de performance » (`http://localhost:3000/d/market-kpis`, rafraîchi toutes les 5 s), l'onglet 5 de l'application (`GET /v1/dashboard/performance`, rôle admin, rafraîchi toutes les 10 s) et les alertes de `alerts.yml`. Un test (`ci/tests/test_observability.py`) échoue si Grafana, l'API ou une alerte lit un KPI que `kpis.yml` ne définit pas.

| KPI (onglet 5) | Règle Prometheus | Source | Objectif | Pourquoi ce seuil |
| --- | --- | --- | --- | --- |
| Requêtes par seconde à travers Kong | `market:gateway_requests:rate1m` | Kong (plugin prometheus) | suivi | Capacité, pas une limite |
| Commandes passées par seconde | `market:orders_created:rate1m` | service commandes, `POST /v1/orders` en 2xx | suivi | 12/s tenues au test de charge, saturation vers 25/s sur la machine CI |
| Messages Kafka par seconde (I7) | `market:kafka_messages:rate1m` | kafka-exporter | suivi | Débit du transfert vers Kafka |
| Commande (Saga complet), p95 | `market:orders_latency_ms:p95_1m` | service commandes | ≤ 1 s | Même budget que `make load` |
| Lectures des services, p95 | `market:reads_latency_ms:p95_1m` | les 6 services, `GET` | ≤ 500 ms | Même budget que `make load` |
| Réponse à travers Kong, p95 | `market:gateway_latency_ms:p95_1m` | Kong | ≤ 1 s | Ce que le client voit, passerelle comprise ; sans le flux des alertes en direct (route `dashboard-stream`, une connexion SSE ouverte plusieurs minutes) |
| Événement → Kafka, max par minute (I3) | `market:pipeline_ingest_latency_ms:max` | lake (`realtime_kpis`), via la Dashboard API | ≤ 1 s | Objectif I3 |
| Réponses en erreur (5xx) | `market:http_errors:ratio_rate1m` | les 6 services, plus les 5xx que Kong renvoie lui-même quand un service ne répond pas (redémarrage) | ≤ 1 % | Seuil de l'alerte `ServiceDegradedErrors` |
| Retard des consommateurs Kafka (I7) | `market:kafka_lag_seconds:max` (en messages par requête et topic : `query_topic:spark_kafka_lag:sum`) | kafka-exporter et les jobs Spark | ≤ 60 s | Seuil de l'alerte `KafkaConsumerLagHigh`. Spark lit toutes les 10 s : environ 10 s de messages attendent toujours |
| Événements en attente dans les outbox | `market:outbox_pending:sum` | services commandes, stock, paiement | suivi | Doit revenir à 0 : sinon Kafka ne reçoit plus les événements |
| Âge de la dernière minute temps réel (I6) | `market:pipeline_freshness_seconds:max` | lake (`realtime_kpis`), via la Dashboard API | ≤ 90 s | Une minute se remplit en 60 s et le job écrit toutes les 10 s : au-delà, le flux est arrêté |

Grafana montre en plus le débit et le p95 par service, les messages par topic, les refus de quota (429), le retard par groupe de consommateurs et la latence événement → alerte par type d'alerte (I4).

**Une commande seule.** Le compteur de `POST /v1/orders` n'existe qu'après la première commande depuis le démarrage du service commandes, et `rate()` ne voit pas de hausse entre « pas de série » et 1 : après un redémarrage, une commande seule restait à 0 /s et son p95 à 0 ms (constaté le 15/12 sur le PC de démo, Saga de 146 ms). Les deux règles ajoutent donc, pendant la minute qui suit la naissance d'une série, sa première valeur comme si elle partait de 0 (`min_over_time(...) unless ... offset 1m`). `observability/prometheus/tests/orders_test.yml` vérifie qu'une commande seule compte 1/60 /s avec son p95, qu'elle disparaît la minute suivante et qu'elle n'est jamais comptée deux fois.

**Retard de Spark.** Spark garde dans son checkpoint les offsets Kafka qu'il a lus et ne les envoie jamais à Kafka : kafka-exporter ne voit donc aucun groupe à mesurer, et le retard restait à 0 quoi qu'il arrive. Chaque job de streaming publie maintenant, après chaque micro-batch, le prochain offset qu'il lira par topic et partition (`data/spark/jobs/stream_metrics.py`, port 9108). Prometheus le soustrait de la fin de chaque partition (`kafka_topic_partition_current_offset`) : c'est le nombre de messages que Kafka garde et que la requête n'a pas encore lus. Si un job s'arrête, sa dernière position est gardée 15 minutes : le retard monte pendant l'arrêt et redescend à la reprise, ce que montre la démo de reprise sur checkpoint. L'objectif est en secondes, pas en messages : le retard en messages est divisé par le débit des topics lus. Un seuil de 1000 messages aurait sonné en permanence (le smoke test mesure environ 1000 messages de clics en attente entre deux micro-batches des requêtes d'alertes, soit une dizaine de secondes) et dix fois plus pendant le Black Friday, alors que 60 s veut dire la même chose quel que soit le trafic.

**Les mesures du pipeline temps réel dans Prometheus.** Le job Spark streaming écrit ses latences dans le lake, pas dans Prometheus. La Dashboard API les relit à chaque collecte de Prometheus et les publie sur son `/metrics` (`app/services/pipeline_metrics.py`) : `market_pipeline_ingest_latency_ms`, `market_pipeline_events_per_minute`, `market_pipeline_last_minute_age_seconds` et `market_pipeline_alert_latency_seconds` (médiane des 20 dernières alertes de chaque type). Si MinIO ne répond pas, ces mesures disparaissent (et l'onglet 5 affiche « Pas de donnée ») sans faire échouer la collecte des autres.

**Deux corrections faites en route.**
- Les histogrammes de latence avaient les intervalles par défaut de la bibliothèque (0,1 s, 0,5 s et 1 s) : une route à 20 ms et une à 90 ms tombaient dans le même intervalle, et le p95 affiché était une interpolation sans valeur. Le kit commun utilise maintenant 14 intervalles de 5 ms à 10 s.
- Le flux d'alertes en direct (Server-Sent Events) restait ouvert tant que le navigateur était sur la page, et chaque connexion fermée comptait comme une « requête » de plusieurs minutes dans le p95 de la Dashboard API. Les KPI de latence l'excluent.

**Vérifié par le smoke test** : les 18 règles sont chargées et évaluées sans erreur, Grafana a le tableau, la route renvoie les 11 indicateurs avec du trafic mesuré, un analyste reçoit 403 ; après le test de charge, le rapport imprime les pics vus par Prometheus pendant la charge et vérifie qu'il a vu plus de 5 commandes par seconde.

## 10. Indicateurs par rôle (tableau « Streaming et rôles » du sujet)

Le sujet demande, pour chaque rôle, au moins deux indicateurs sur Grafana, avec une cible indicative. Le tableau Grafana « Clic & Frag · Temps réel par rôle » (`observability/grafana/dashboards/roles.json`, uid `market-roles`) a une ligne par rôle ; chaque indicateur est une règle du groupe `roles` de `observability/prometheus/kpis.yml`, testée sur des séries simulées (`observability/prometheus/tests/roles_test.yml`, en CI).

| Rôle | Adéquation au streaming | Indicateurs (règle) | Cible du sujet | Notre choix |
| --- | --- | --- | --- | --- |
| service_account (paiement) | Très forte | Latence de l'alerte d'échec de paiement (`market:payment_alert_latency_seconds:median`) ; p99 de `POST /v1/payments` (`market:payments_latency_ms:p99_1m`) ; événements en attente dans les outbox (`market:outbox_pending:sum`) | p99 < 2 s, écart de comptage 0 | Une dizaine de secondes : micro-batch de 10 s (écart assumé, `docs/architecture/justification.md` section 5). Aucun événement perdu : il attend dans l'outbox tant que Kafka ne l'a pas accusé. |
| admin | Forte | Retard des consommateurs Kafka (`market:kafka_lag_seconds:max`) ; taux d'erreur (`market:http_errors:ratio_rate1m`) ; services arrêtés (`market:services_down:count`) | Lag < 1 000 messages, panne vers alerte < 10 s, erreurs < 1 % | Lag < 60 s de trafic (section 9) ; collecte toutes les 5 s, alerte `ServiceDown` après 10 s. |
| logistics | Forte | Latence des alertes de stock et de saturation (`market:stock_alert_latency_seconds:max`) ; messages par seconde sur `inventory` et `shipments` (`market:logistics_messages:rate1m`) | p95 < 5 s | Contrôle à chaque mouvement de stock, Kafka partitionné par `warehouse_id` ; mesuré 0 s en médiane (section 4). |
| analyst | Moyenne | Fraîcheur (`market:pipeline_freshness_seconds:max`) ; p95 de la Dashboard API (`market:dashboard_latency_ms:p95_1m`) ; taille moyenne et nombre des fichiers Delta (`table:lake_avg_file_bytes:max`, `table:lake_files:max`) | Fraîcheur ≤ 90 s (I6), API p95 < 500 ms, pas de milliers de petits fichiers | Micro-batch de 10 s, agrégats pré-calculés. Les fichiers sont comptés dans le journal Delta par la Dashboard API (sans lire les données). Pas encore de compactage (section 6) : l'indicateur montre quand il devient nécessaire. |
| catalog_manager | Faible | Mutations par résultat sur 1 h (`outcome:catalog_mutations:increase1h`) et part en erreur (`market:catalog_mutation_errors:ratio_1h`) ; délai de prise en compte d'un prix, p95 sur 1 h (`market:catalog_event_delay_seconds:p95_1h`) | Erreurs 4xx et 5xx des mutations, prix pris en compte < 1 min | Pas de streaming : une API classique. GraphQL répond 200 même en cas d'erreur, donc chaque mutation compte son résultat (ok, 4xx, 5xx). Le délai va de la modification à l'événement `product_updated` accusé par Kafka ; les commandes lisent le prix au catalogue à chaque commande, pour elles c'est immédiat. |

**Vérifié par** : les tests des services (compteur des mutations, délai mesuré par le relais, fichiers Delta comptés), `promtool test rules` sur les règles, `ci/tests/test_observability.py` (deux indicateurs au moins par rôle, uniquement des règles définies), et le smoke test (tableau présent dans Grafana, règles évaluées sans erreur, fichiers mesurés pour les 3 tables).
