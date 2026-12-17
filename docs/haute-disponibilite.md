# Haute disponibilité : service commandes et Kafka (critère 10)

Deux briques sont redondantes, chacune avec un test de panne qui tourne sur la vraie stack :

- **le service commandes**, qui porte le Saga (prix, réservation du stock, paiement, confirmation) : s'il tombe, plus personne ne peut commander. Il tourne en **deux instances** derrière Kong, et un test arrête puis fait planter une instance pendant une charge réelle (sections 1 à 4) ;
- **Kafka**, qui transporte tous les événements (commandes, paiements, stock, clics) vers le lac et les alertes : c'est un **cluster de 3 brokers**, chaque partition a 3 copies, et un test arrête un broker pendant que des commandes passent (section 5).

## 1. Ce qui est déployé

| Élément | Où | Rôle |
| --- | --- | --- |
| `orders-service` et `orders-service-2` | `docker-compose.yml` | Même image, même base. La deuxième démarre quand la première est saine : une seule joue les migrations Alembic et les données de démo. Chaque instance signe ses réponses (en-tête `X-Instance: orders-1` ou `orders-2`) et ses traces (`service.instance.id`). |
| Upstream `orders-upstream` | `gateway/kong.yml.tmpl` | Kong répartit les appels à tour de rôle (round robin) entre les deux cibles. |
| Adresses fixes | `docker-compose.yml` (réseau `market` en 10.213.0.0/16) | Les cibles de l'upstream sont les IP fixes des deux instances (10.213.200.11 et .12), pas leurs noms. Un conteneur arrêté disparaît du DNS de Docker, et Kong 3.7 ne redemande un nom en échec que toutes les 30 s (`REQUERY_INTERVAL`, codé en dur) : dans le smoke test, une instance redémarrée est restée hors rotation plus de 40 s, et tuer l'autre pendant ce temps a laissé Kong sans instance (47 commandes en échec). Avec une IP, seules les sondes décident : l'instance revient dès que `/health` répond. |
| Health checks actifs | idem | `GET /health` sur chaque instance toutes les 2 s. 2 échecs (refus, délai de 1 s dépassé, mauvais statut) la sortent de la rotation, 2 succès l'y remettent. |
| Health checks passifs | idem | Une connexion refusée ou un délai dépassé sur un vrai appel la sortent tout de suite, sans attendre la sonde. Les réponses 5xx ne comptent pas : un 503 veut dire qu'une dépendance du Saga (paiement, stock) est en panne, et l'autre instance répondrait la même chose. |
| `connect_timeout: 2000`, `retries: 3` | service `orders` de Kong | Une instance arrêtée ne bloque pas un appel 60 s (valeur par défaut) : Kong abandonne en 2 s et essaie l'autre. |
| Arrêt propre | `services/orders-service/start.sh` | Sur `docker stop` (SIGTERM), uvicorn n'accepte plus de connexions, termine les appels en cours (8 s au plus, avant le SIGKILL de Docker à 10 s), puis s'arrête. |
| Prometheus, santé des services | `prometheus.yml`, `dashboard-api` | Les deux instances sont suivies séparément : `/v1/dashboard/services-health` (onglet 5) liste 7 services, dont `orders-service` et `orders-service-2`. |

## 2. Pourquoi deux instances ne cassent rien

Deux copies du même service sur la même base posent trois questions. Chacune a sa réponse dans le code, et la dernière a demandé une correction.

- **Deux reprises du même Saga en même temps** (la tâche de reprise tourne dans chaque instance, toutes les 5 s, sur les commandes `pending` depuis plus de 15 s). Chaque appel est idempotent (`<clé>:reserve`, `<clé>:pay`) et le statut final n'est écrit que si la commande est encore `pending` (`UPDATE … WHERE status = 'pending'`), avec son événement dans la même transaction. Deux reprises simultanées ne réservent, ne débitent et ne publient qu'une fois.
- **Un client qui renvoie sa commande à l'autre instance** (la première est tombée au milieu). Même `Idempotency-Key` : l'autre instance retrouve la commande déjà créée et reprend son Saga là où il s'était arrêté (`place_order`, étape 0). Pas de doublon.
- **Deux relais outbox sur la même table.** Avant cette version, chaque instance lisait les mêmes lignes non publiées : chaque événement partait **deux fois** dans Kafka, et les événements d'une commande pouvaient se croiser (`order_paid` avant `order_created`). Le lac dédoublonne sur `event_id`, mais le job temps réel `spark-alerts` compte les événements tels quels : les KPI par minute et l'alerte « paiements échoués » auraient été doublés. **Correction :** chaque tour du relais prend un verrou PostgreSQL pour la durée de sa transaction (`pg_try_advisory_xact_lock`, un verrou par schéma). Celui qui ne l'obtient pas passe son tour. Si l'instance qui le tient meurt, PostgreSQL termine sa transaction et libère le verrou : l'autre relais prend la suite au tour suivant, et les lignes envoyées mais pas encore marquées repartent (au moins une fois, dédoublonnées sur `event_id`). Testé sur un vrai PostgreSQL (`tests/test_outbox_relay.py`, joué par le job CI `database-scripts`) : 1 200 événements, deux relais, chacun envoyé une fois et dans l'ordre ; sans le verrou, 2 400 envois dans le désordre.

## 3. Le test de bascule

`make failover` (sous Windows : `bash ci/load/failover.sh` depuis Git Bash), aussi joué par le smoke test (section 4, « Failure test 3 »).

Pendant 90 s, k6 (`ci/load/failover.js`) passe **par Kong**, comme un vrai client : 5 commandes par seconde (30 % refusées au paiement, donc compensées) et 2 listes de commandes par seconde. En même temps, le script :

| Instant | Panne | Ce qu'on attend |
| --- | --- | --- |
| t = 20 s | `docker compose stop orders-service` (arrêt propre) | Les appels en cours finissent ; Kong envoie les suivants à `orders-service-2`. |
| t = 35 s | redémarrage | Les sondes la remettent dans la rotation en quelques secondes. |
| t = 55 s | `docker compose kill orders-service-2` (plantage, SIGKILL) | Les Sagas en cours sont coupés au milieu. Kong répond 502 à ces appels ; le client les renvoie avec la même clé, l'autre instance reprend le Saga. |
| t = 70 s | redémarrage | Retour dans la rotation. |

Le client se comporte comme une application soigneuse : sans réponse, ou sur 502/503/504, il renvoie **la même requête avec la même `Idempotency-Key`** (3 fois au plus, à 0,5 s d'intervalle). C'est sans risque grâce à l'idempotence, et c'est ce qu'on demande à tout client d'une API de paiement. Ces renvois sont comptés et affichés.

**Règles pour réussir :**
- aucune commande ni lecture sans réponse finale (`failed_after_retries == 0`) ;
- les deux instances ont répondu (`answers_by_instance{instance:orders-1}` et `orders-2` > 0) ;
- l'instance arrêtée est revenue dans la rotation (18 s au plus après son redémarrage) avant que l'autre soit tuée ; sinon le script ne tue pas la seconde et échoue ;
- les deux instances sont de nouveau `HEALTHY` pour Kong à la fin (API d'admin, `/upstreams/orders-upstream/health`) ;
- les 11 règles d'intégrité de `ci/load/integrity.sql` à 0 : aucune commande restée `pending`, aucun double paiement, stock jamais négatif ni survendu, un `order_created` et un événement final par commande, outbox vide.

Le rapport affiche aussi ce que Kong voit de chaque instance juste après chaque panne, le nombre de renvois du client et la latence des commandes renvois compris.

## 4. Dernière mesure

Smoke test sur GitHub Actions du 17 décembre 2026 (commit `4902593`, « Failure test 3 », 126 s) :

| Mesure | Résultat |
| --- | --- |
| Arrêt propre d'orders-1 à t = 20 s | Kong le voit `UNHEALTHY` 6 s plus tard ; de retour dans la rotation 30 s après son redémarrage |
| Arrêt brutal d'orders-2 (SIGKILL) à t = 65 s | Kong le voit `UNHEALTHY` aussitôt |
| Commandes | 295 payées, 154 paiements refusés, 2 en rupture, **0 échouée** ; 0 lecture échouée |
| Réponses par instance | orders-2 : 266, orders-1 : 185 |
| Renvois du client absorbés (même Idempotency-Key) | 0 |
| `POST /v1/orders` via Kong, renvois compris | médiane 98 ms, p95 218 ms, max 466 ms |
| Intégrité (`ci/load/integrity.sql`) | 0 violation ; les deux instances `HEALTHY` à la fin |

Le même passage arrête aussi un broker Kafka sur trois (« Failure test 2b », section 5) : 5 commandes sur 5 payées, aucun événement perdu, broker resynchronisé. Total : 153 vérifications sur 153.

**Après avoir récupéré cette version**, une stack déjà lancée doit faire une fois `make down`, ou sous Windows `docker compose --profile data --profile obs --profile ui --profile load down --remove-orphans` (tous les profils, sans `-v` : les données restent ; avec un simple `docker compose down`, les conteneurs des profils data, obs et ui gardent l'ancien réseau et Kafka ne trouve plus son propre nom, `UnknownHostException: kafka`), puis `up -d --build`, pour que Docker recrée le réseau avec son sous-réseau fixe.

## 5. Kafka : 3 brokers, 3 copies de chaque message

### Ce qui est déployé

| Élément | Où | Rôle |
| --- | --- | --- |
| `kafka`, `kafka-2`, `kafka-3` | `docker-compose.yml` | Trois nœuds KRaft (chacun broker et contrôleur, pas de ZooKeeper), un volume chacun (`kafka-1-data`, `kafka-2-data`, `kafka-3-data`). Les 3 contrôleurs votent : le cluster garde un contrôleur actif tant que 2 nœuds sur 3 tournent. Le premier garde le nom `kafka`, donc les commandes des docs (`docker compose exec kafka …`) marchent toujours. 384 Mo de tas Java et 768 Mo au plus par broker (environ 300 Mo utilisés au repos chacun). |
| 3 copies par partition | `data/kafka/create_topics.sh` | Chaque topic est créé avec `--replication-factor 3` : une copie sur chaque broker, le leader de chaque partition sur un broker différent (partition 0 sur le broker 1, partition 1 sur le 2, partition 2 sur le 3 pour `orders`). Topics internes (offsets des groupes de consommateurs, transactions) aussi en 3 copies. |
| `min.insync.replicas=2` et `acks=all` | topics, et les producteurs (relais outbox de chaque service, générateur, Spark) | Une écriture n'est confirmée qu'une fois **reçue par 2 brokers au moins**. Si le leader meurt juste après, un autre broker a déjà le message : rien n'est perdu. |
| `unclean.leader.election.enable=false` | brokers | Un broker en retard ne peut pas devenir leader : on préfère bloquer une partition que perdre des messages confirmés. |
| Liste des 3 brokers | `KAFKA_BOOTSTRAP` de chaque service, Spark, générateur, Kafka UI, kafka-exporter | Chaque client connaît les 3 adresses : s'il redémarre pendant qu'un broker est arrêté, il se connecte aux autres. |
| Alertes Prometheus | `observability/prometheus/alerts.yml` | `KafkaBrokerDown` (moins de 3 brokers vus par kafka-exporter, après 15 s) et `KafkaUnderReplicatedPartitions` (des partitions ont moins de 3 copies à jour, après 1 min). Testées sur des séries simulées en CI (`tests/kafka_brokers_test.yml`). |

### Ce qui se passe selon le nombre de brokers arrêtés

| Brokers en marche | Commandes (API) | Événements | Pourquoi |
| --- | --- | --- | --- |
| 3 | normales | publiés tout de suite | cas normal |
| **2** | **normales** | **publiés tout de suite**, rien en attente | Les partitions dont le leader est tombé élisent un autre leader parmi les copies à jour en quelques secondes. Il reste 2 copies, `min.insync.replicas=2` est respecté. Le broker qui revient recopie ce qu'il a manqué, puis repasse dans les copies à jour (ISR). |
| 1 | normales | **en attente dans l'outbox**, publiés au retour d'un 2ᵉ broker | Une seule copie ne suffit plus pour `acks=all` : Kafka refuse l'écriture plutôt que de la confirmer sur un seul disque. C'est le choix de la cohérence (CP du théorème CAP) pour des commandes et des paiements. |
| 0 | normales | en attente dans l'outbox | Kafka n'est pas sur le chemin d'une commande (pattern outbox, « Failure test 2 » du smoke test). |

Mesuré sur la stack (conteneur Linux, 17/12) : avec 2 brokers arrêtés, une commande répond 201 en 0,1 s, ses 2 événements attendent dans l'outbox et partent **7 s** après le redémarrage des brokers ; avec les 3 arrêtés, l'outbox se vide 10 s après leur redémarrage.

### Le test de bascule Kafka

`make kafka-failover` (sous Windows : `powershell -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1`), aussi joué par le smoke test (« Failure test 2b »). Par défaut il arrête `kafka`, le broker 1, celui que tous les clients connaissaient seul avant le passage à 3 brokers (`BROKER=kafka-2` ou `-Broker kafka-2` pour en choisir un autre).

1. Affiche les copies du topic `orders` : `Replicas: 1,2,3`, `Isr: 1,2,3` pour chaque partition.
2. `docker compose stop kafka`, puis affiche de nouveau : le leader de la partition 0 est passé du broker 1 à un autre, `Isr` ne contient plus le 1.
3. Passe 5 commandes par Kong : chacune doit répondre **201 paid**.
4. Vérifie que les outbox (commandes, paiements, stock) se vident **sans attendre le retour du broker**, et que le topic `orders` a bien reçu les nouveaux événements.
5. `docker compose start kafka`, attend qu'aucune partition n'ait moins de 3 copies à jour, et affiche le résultat final.

Premier passage (conteneur Linux, 17/12) :

```
[16:22:17] docker compose stop kafka
[16:22:25] with kafka down (leaders moved, Isr = 2 brokers):
Partition: 0	Leader: 2	Replicas: 1,2,3	Isr: 2,3
Partition: 1	Leader: 2	Replicas: 2,3,1	Isr: 2,3
Partition: 2	Leader: 3	Replicas: 3,1,2	Isr: 3,2
[16:22:28] order 1 -> 201 61 paid          (… 5 commandes payées)
[16:22:30] events still waiting in the outboxes: 0
[16:22:32] new events in topic orders while kafka was down: 10
[16:22:43] kafka back in sync after 11 s
[16:22:45] kafka failover: PASSED (5/5 orders paid, 0 event lost, kafka back in sync)
```

**Après avoir récupéré cette version**, la stack doit être arrêtée entièrement une fois (tous les profils, `--remove-orphans`) : le broker unique et son volume `kafka-data` sont remplacés par 3 brokers et 3 nouveaux volumes. Les topics sont recréés vides (3 copies) ; les données de PostgreSQL, MongoDB et du lac restent. Les jobs Spark streaming reprennent sur les nouveaux topics (`failOnDataLoss=false`). L'ancien volume `market_kafka-data` ne sert plus et peut être supprimé (`docker volume rm market_kafka-data`).

## 6. Limites

- **Adresses fixes.** Elles remplacent ici un service discovery, que Docker Compose ne fournit pas pour un upstream Kong. Si le sous-réseau 10.213.0.0/16 est déjà pris sur une machine (VPN), on le change dans `docker-compose.yml` et dans `gateway/kong.yml.tmpl`. Sur Kubernetes, l'upstream pointerait vers le Service, et l'état des pods viendrait des readiness probes.

- **Le reste n'est pas répliqué.** PostgreSQL, MongoDB, MinIO et Kong lui-même ont un seul nœud (voir `docs/architecture/justification.md`, « Un seul nœud »). En production : PostgreSQL avec un réplica en streaming et bascule automatique (Patroni), MongoDB en replica set, deux nœuds Kong derrière un répartiteur.
- **Les 3 brokers sont sur la même machine.** Le test montre la réplication et l'élection d'un leader, pas la perte d'un disque ou d'une machine. En production, un broker par machine (ou par zone de disponibilité), avec `broker.rack` pour que les 3 copies soient sur 3 zones. La mémoire passe d'1 Go (un broker) à 3 × 768 Mo au plus.
- **Un plantage coupe les appels en cours.** Kong ne renvoie jamais seul un POST déjà transmis à une instance (il pourrait créer une commande deux fois) : c'est au client de le renvoyer avec la même clé, et c'est pour cela que la clé est obligatoire. Un arrêt propre, lui, ne coupe rien.
- **Les appels internes ne passent pas par Kong.** `catalog-service` appelle `orders-service` directement (nom Docker) : si cette instance est arrêtée, ses appels échouent jusqu'à son retour. En production, un service discovery (Kubernetes Service) ferait l'équilibrage pour les appels internes aussi.
- **Même machine.** Les deux instances tournent sur le même hôte Docker : elles résistent à la panne d'un processus, pas à celle de la machine. Sur Kubernetes, deux réplicas sur deux nœuds (`podAntiAffinity`) et un `PodDisruptionBudget` couvriraient ce cas.
