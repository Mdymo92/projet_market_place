# Haute disponibilité du service commandes (critère 10)

Le service commandes porte le Saga (prix, réservation du stock, paiement, confirmation) : s'il tombe, plus personne ne peut commander. Il tourne donc en **deux instances** derrière Kong, et un test arrête puis fait planter une instance pendant une charge réelle.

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

À compléter avec le premier passage du smoke test sur GitHub Actions et un passage sur le portable (`bash ci/load/failover.sh`) : commandes payées / refusées, renvois absorbés, p95, intégrité.

**Après avoir récupéré cette version**, une stack déjà lancée doit faire une fois `make down`, ou sous Windows `docker compose --profile data --profile obs --profile ui --profile load down --remove-orphans` (tous les profils, sans `-v` : les données restent ; avec un simple `docker compose down`, les conteneurs des profils data, obs et ui gardent l'ancien réseau et Kafka ne trouve plus son propre nom, `UnknownHostException: kafka`), puis `up -d --build`, pour que Docker recrée le réseau avec son sous-réseau fixe.

## 5. Limites

- **Adresses fixes.** Elles remplacent ici un service discovery, que Docker Compose ne fournit pas pour un upstream Kong. Si le sous-réseau 10.213.0.0/16 est déjà pris sur une machine (VPN), on le change dans `docker-compose.yml` et dans `gateway/kong.yml.tmpl`. Sur Kubernetes, l'upstream pointerait vers le Service, et l'état des pods viendrait des readiness probes.

- **Le reste n'est pas répliqué.** PostgreSQL, Kafka, MinIO et Kong lui-même ont un seul nœud (voir `docs/architecture/justification.md`, « Un seul nœud »). Le test montre la bascule d'un service sans état, pas d'une base. En production : PostgreSQL avec un réplica en streaming et bascule automatique (Patroni), 3 brokers Kafka avec `min.insync.replicas=2`, deux nœuds Kong derrière un répartiteur.
- **Un plantage coupe les appels en cours.** Kong ne renvoie jamais seul un POST déjà transmis à une instance (il pourrait créer une commande deux fois) : c'est au client de le renvoyer avec la même clé, et c'est pour cela que la clé est obligatoire. Un arrêt propre, lui, ne coupe rien.
- **Les appels internes ne passent pas par Kong.** `catalog-service` appelle `orders-service` directement (nom Docker) : si cette instance est arrêtée, ses appels échouent jusqu'à son retour. En production, un service discovery (Kubernetes Service) ferait l'équilibrage pour les appels internes aussi.
- **Même machine.** Les deux instances tournent sur le même hôte Docker : elles résistent à la panne d'un processus, pas à celle de la machine. Sur Kubernetes, deux réplicas sur deux nœuds (`podAntiAffinity`) et un `PodDisruptionBudget` couvriraient ce cas.
