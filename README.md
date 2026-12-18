# Clic & Frag : plateforme data e-commerce

Clic & Frag est une boutique en ligne de souris gamer (198 modèles). Ce dépôt contient toute sa plateforme data et e-commerce : les bases de données, les microservices, la passerelle d'API, le streaming Kafka, le Data Lake, l'application web et l'observabilité. Dans le code et l'infrastructure, la plateforme garde son nom court, `market`.

Projet de fin de semestre du MS Data & IA (EFREI). Le point d'entrée pour savoir ce qui est fait et pourquoi ces choix : [`docs/projet.md`](docs/projet.md).

![Architecture de la plateforme](docs/architecture/architecture.png)

## Sommaire

- [Ce que fait la plateforme](#ce-que-fait-la-plateforme)
- [Architecture](#architecture)
- [Démarrage rapide](#démarrage-rapide)
- [Accès et comptes de test](#accès-et-comptes-de-test)
- [Démos en une commande](#démos-en-une-commande)
- [Organisation du dépôt](#organisation-du-dépôt)
- [Tests et intégration continue](#tests-et-intégration-continue)
- [Sécurité et données personnelles](#sécurité-et-données-personnelles)
- [Documentation](#documentation)
- [Règles de développement](#règles-de-développement)

## Ce que fait la plateforme

Le sujet est découpé en quatre volets, tous couverts.

| Volet | Ce qui est en place |
| --- | --- |
| 1. Stockage SQL et NoSQL | PostgreSQL pour les commandes, le stock, les paiements et les comptes (un schéma et un rôle par service, commandes partitionnées par mois, contraintes d'intégrité). MongoDB pour le catalogue de souris, avec un validateur de schéma et des attributs libres par produit. Sauvegarde et restauration. |
| 2. Data Lake | Delta Lake sur MinIO en zones `raw`, `staging`, `curated`, `consumption` et `quarantine`. Trois sources de trois natures : PostgreSQL (structuré), MongoDB (semi-structuré) et Kafka (événements). Contrôles qualité, dédoublonnage, email client remplacé par un hash salé, catalogue de données avec une fiche par table. |
| 3. Plateforme et API | Microservices FastAPI (auth, commandes, stock, paiement, dashboard) et GraphQL (catalogue) derrière Kong. JWT, contrôle des rôles dans chaque service, quotas, circuit breaker, Saga de commande avec compensation et outbox transactionnelle. Deux instances du service commandes et trois brokers Kafka pour la haute disponibilité. |
| 4. Temps réel | Spark Structured Streaming lit Kafka : KPI par minute et 5 types d'alertes (pic de commandes, paiements échoués, panier abandonné, stock bas, entrepôt saturé), poussées en direct dans le navigateur. |

L'application web propose six onglets selon le rôle de la personne connectée, et une boutique pour les visiteurs et les clients.

| Onglet | Contenu | Rôles |
| --- | --- | --- |
| 1. Vue d'ensemble | KPI du jour, commandes par heure, top produits, KPI par minute, alertes en direct | admin, catalog_manager, analyst, logistics |
| 2. Commandes | liste des commandes, trace du Saga de chaque commande (en millisecondes), nouvelle commande (admin) | admin, analyst, logistics |
| 3. Catalogue | recherche, fiche produit, création, modification, archivage, suppression, "souris similaires" | tout le personnel (écriture : admin, catalog_manager) |
| 4. Logistique | remplissage des entrepôts, stock bas, alertes logistiques en direct | admin, analyst, logistics |
| 5. Observabilité | KPI de performance par rapport à leurs objectifs, santé des services | admin |
| 6. Accès & rôles | matrice des droits, utilisateurs, création de compte, changement de rôles | admin |
| Boutique | vitrine, fiche produit, panier, "Mes commandes" | visiteurs et clients |

Bonus : les **"souris similaires"**. Un job Spark mélange les caractéristiques des souris (MongoDB), les produits regardés ensemble (clics Kafka) et les produits achetés ensemble (PostgreSQL) pour proposer, sous chaque fiche produit, les souris qui ressemblent le plus à celle qu'on regarde ([`docs/recommandations.md`](docs/recommandations.md)).

## Architecture

| Couche | Technologies | Rôle |
| --- | --- | --- |
| Interface | React, Vite, TypeScript (port 5173) | application web, ne parle qu'à Kong |
| Passerelle | Kong 3.7 sans base (port 8000) | vérifie le JWT (401), applique les quotas (429), répartit la charge |
| Services | Python 3.12, FastAPI, Ariadne (GraphQL), SQLAlchemy 2 et Alembic | auth, orders (x2), stock, payment, catalog, dashboard-api |
| Stockage | PostgreSQL 16, MongoDB 7 | données métier, catalogue |
| Streaming | Kafka 3.8 en KRaft, 3 brokers, 3 réplicas par partition | événements de commande, paiement, stock, clics, alertes |
| Data Lake | Spark 3.5, Delta Lake 3.2, MinIO | batch et streaming, zones du lake |
| Observabilité | Prometheus, Grafana, OpenTelemetry, Jaeger, Loki | métriques, tableaux de bord, traces, logs |

Comment passe une commande : le navigateur appelle Kong, qui vérifie le token et transmet au service commandes. Celui-ci orchestre le Saga : prix lu dans le catalogue, réservation du stock, paiement, puis confirmation ou compensation. Chaque étape est tracée dans la commande et dans Jaeger. Les événements partent vers Kafka par une table outbox écrite dans la même transaction que la commande : une panne de Kafka ne fait échouer aucune commande et ne perd aucun événement. Spark lit ensuite Kafka pour les alertes en temps réel et alimente le lake, que la Dashboard API lit pour les onglets.

Les choix techniques et leurs raisons sont dans [`docs/architecture/justification.md`](docs/architecture/justification.md) et dans les ADR de [`docs/adr/`](docs/adr/).

## Démarrage rapide

**Prérequis :** Docker Desktop avec environ 10 Go de mémoire pour toute la plateforme. `make` est pratique mais pas obligatoire : chaque commande a son équivalent `docker compose` (Windows ci-dessous).

### Linux, macOS ou Git Bash

```bash
make up-all    # premier lancement : crée .env depuis .env.example, démarre tout
               # (core + data + obs + ui) et attend le service auth
make ps        # état des conteneurs
make lake      # chaîne batch du lake (environ 8 minutes) : remplit les KPI des onglets 1 et 4
```

### Windows (PowerShell, sans make)

```powershell
Copy-Item .env.example .env        # premier lancement seulement, puis changer les mots de passe
docker compose --profile data --profile obs --profile ui up -d --build
docker compose --profile data --profile obs --profile ui ps
```

La chaîne batch du lake, job par job, dans l'ordre :

```powershell
docker compose --profile data --profile batch run --rm spark-batch
docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw
docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging
docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh staging_to_curated
docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh curated_to_consumption
```

Lancer ces commandes Spark depuis PowerShell, pas depuis Git Bash : Git Bash réécrit le chemin `/app/...` (ou alors préfixer par `MSYS_NO_PATHCONV=1`).

Pour arrêter : `make down`, ou sous Windows `docker compose --profile data --profile obs --profile ui down --remove-orphans`. Toujours arrêter tous les profils, sinon des conteneurs restent sur l'ancien réseau. `make clean` (ou `down -v`) supprime aussi les volumes de données.

## Accès et comptes de test

| Outil | Adresse |
| --- | --- |
| Application web (boutique et onglets) | http://localhost:5173 |
| Passerelle d'API Kong (toutes les API) | http://localhost:8000 |
| Grafana | http://localhost:3000 |
| Jaeger (traces) | http://localhost:16686 |
| Prometheus | http://localhost:9090 |
| Kafka UI | http://localhost:8080 |
| Console MinIO (lake) | http://localhost:9001 |
| Spark UI | http://localhost:4040 |

Le service auth crée les comptes de test à chaque démarrage, s'ils n'existent pas encore. Les mots de passe sont dans `.env` (valeurs par défaut de `.env.example`).

| Compte | Rôle | Variable du mot de passe |
| --- | --- | --- |
| `admin@market.local` | admin | `SEED_ADMIN_PASSWORD` |
| `catalog@market.local` | catalog_manager | `SEED_CATALOG_MANAGER_PASSWORD` |
| `analyst@market.local` | analyst | `SEED_ANALYST_PASSWORD` |
| `logistics@market.local` | logistics | `SEED_LOGISTICS_PASSWORD` |
| `client36@example.com` | customer | `SEED_CUSTOMER_PASSWORD` |
| Grafana | admin | `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` |

Vérification rapide de la sécurité par la passerelle :

```bash
curl -s localhost:8000/v1/auth/login -H 'content-type: application/json' \
  -d '{"email":"analyst@market.local","password":"<SEED_ANALYST_PASSWORD>"}'
curl -i localhost:8000/v1/orders                                     # 401 : pas de token
curl -i localhost:8000/v1/orders -H "Authorization: Bearer <token>"  # 200 : analyst peut lire
make go-dashboard-as-customer                                        # 403 : un client n'a pas accès au dashboard
```

## Démos en une commande

| Commande | Ce qu'elle montre |
| --- | --- |
| `make black-friday` | 90 s de trafic x10 : le job de streaming lève une alerte `order_spike`, visible en direct dans l'onglet 1 |
| `make load` | test de charge k6 du Saga (60 s), puis 11 règles d'intégrité vérifiées en SQL ([`docs/performance.md`](docs/performance.md)) |
| `make failover` | une instance du service commandes arrêtée puis tuée pendant que les commandes passent par Kong ([`docs/haute-disponibilite.md`](docs/haute-disponibilite.md)) |
| `make kafka-failover` | un broker Kafka sur 3 arrêté : les commandes restent payées et leurs événements arrivent dans Kafka |
| `make backup` puis `make restore` | sauvegarde et restauration de PostgreSQL et MongoDB |
| `make go-dashboard-as-analyst` | le même appel accepté pour un analyste (200) et refusé pour un client (403 avec `go-dashboard-as-customer`) |

Sous Windows, les tests de haute disponibilité ont leur version PowerShell : `powershell -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1`. `make help` liste toutes les commandes.

## Organisation du dépôt

```
contracts/            contrats écrits avant le code : OpenAPI (REST), schéma GraphQL, schémas JSON des événements Kafka
services/             un dossier autonome par microservice (ADR-007)
  auth-service/         utilisateurs, rôles, JWT, refresh, comptes de service
  orders-service/       commandes et Saga
  stock-service/        entrepôts, stock, réservations
  payment-service/      paiements simulés (refusés au-dessus de 200 EUR)
  catalog-service/      GraphQL sur MongoDB (+ mongo/ : validateur, index, 198 souris)
data/                 volet data (voir data/README.md)
  dashboard-api/        API des onglets 1, 4 et 5 (lake, API Stock, Prometheus)
  generator/            générateur d'événements (clics, expéditions) vers Kafka
  kafka/                création des topics
  spark/                jobs Spark batch et streaming, et leurs tests
  lake/                 zones, contrôles qualité, catalogue de données, outils MinIO
  sources/              fichier source des souris (fiche technique communautaire)
db/postgres/          init/ (rôles et schémas seulement), explain/ (démos avant et après index)
gateway/              configuration déclarative de Kong (JWT, quotas, routes, upstream)
observability/        Prometheus (règles et alertes), tableaux Grafana, collecteur OpenTelemetry, Loki
ui/                   application web React (voir ui/README.md)
ci/                   smoke test de toute la plateforme, tests de charge et de panne, contrôles transverses
scripts/              import du catalogue, lancement des tests, sauvegardes, synchronisation du kit commun
docs/                 ADR, matrice des droits, architecture, performance, qualité, haute disponibilité
```

Chaque service Python suit la même structure :

```
<nom>-service/
  app/
    main.py             application FastAPI : routes, gestion des erreurs, métriques, traces
    core/               réglages, logs, observabilité, connexion à la base ou à MongoDB, outbox
    routers/            couche HTTP (ou GraphQL) : un fichier par ressource
    schemas/            modèles Pydantic des requêtes et réponses (d'après contracts/)
    services/           logique métier
    repositories/       requêtes SQL ou MongoDB
    models/             tables SQLAlchemy
    clients/            appels aux autres services (ResilientClient : timeout, retry, circuit breaker)
    security/           JWT, matrice des droits, dépendance require()
    exceptions/         erreurs et handlers ({"detail", "code", "request_id"})
  alembic/              migrations du schéma de ce service (services SQL)
  tests/                tests de ce service
  Dockerfile  requirements.txt  .env.example  start.sh
```

## Tests et intégration continue

```bash
pip install -r requirements-dev.txt
make lint      # ruff
make test      # tests de chaque service, puis ci/tests (sans Docker)
make ui-test   # application web : lint, types, tests unitaires, build
make smoke     # démarre toute la plateforme et lance ci/smoke-test.sh
```

Sous Windows, le smoke test complet se lance avec `powershell -ExecutionPolicy Bypass -File ci\smoke-test.ps1` sur une stack démarrée.

GitHub Actions lance à chaque push : lint, tests de chaque service, migrations PostgreSQL jouées deux fois sur une vraie base, tests des jobs Spark sur un Spark local, tests des règles Prometheus avec `promtool`, tests de l'application web, puis le smoke test de bout en bout sur la plateforme complète (sécurité, isolation des bases, Saga, Kafka, lake, alertes, pannes, quotas).

## Sécurité et données personnelles

- Aucun secret dans le dépôt : tout passe par `.env`, ignoré par git.
- Kong vérifie l'identité (JWT valide, sinon 401) ; chaque service vérifie le rôle (sinon 403) avec la matrice de [`docs/rbac.md`](docs/rbac.md). Chaque refus est loggé.
- Chaque service n'a accès qu'à son propre schéma PostgreSQL. Le lake lit avec des comptes en lecture seule (`analytics_reader`).
- Mots de passe hashés avec bcrypt, refresh tokens à usage unique stockés hashés, tokens valables 15 minutes.
- Dans le lake, l'email et le nom des clients restent dans la zone `raw` : à partir de `staging`, il ne reste qu'un hash salé.

## Documentation

| Document | Contenu |
| --- | --- |
| [`docs/projet.md`](docs/projet.md) | état du projet, ce qui reste, pourquoi ces choix |
| [`docs/architecture/`](docs/architecture/) | schéma d'architecture et justification des choix |
| [`docs/adr/`](docs/adr/) | décisions d'architecture (ADR 001 à 011) |
| [`docs/rbac.md`](docs/rbac.md) | matrice des droits par rôle |
| [`docs/performance.md`](docs/performance.md) | indicateurs, objectifs, tests de charge et mesures |
| [`docs/haute-disponibilite.md`](docs/haute-disponibilite.md) | deux instances du service commandes, trois brokers Kafka, tests de panne |
| [`docs/qualite-donnees.md`](docs/qualite-donnees.md) | règles de qualité du lake et rapport |
| [`docs/recommandations.md`](docs/recommandations.md) | le bonus "souris similaires" |
| [`data/README.md`](data/README.md) | volet data : batch du lake, Dashboard API, temps réel |
| [`data/lake/catalogue/`](data/lake/catalogue/) | catalogue de données : une fiche par table du lake |
| [`ui/README.md`](ui/README.md) | application web et direction artistique |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | conventions de développement |

## Règles de développement

- **Contrat d'abord :** modifier `contracts/` avant le code.
- **Argent en centimes entiers**, jamais en flottants.
- **Idempotence :** chaque POST qui change un état prend un en-tête `Idempotency-Key`.
- **Événements** envoyés par l'outbox, jamais directement depuis une requête.
- **Lake :** la zone `raw` n'est jamais modifiée ; les lignes rejetées vont en `quarantine` avec leur raison.
- **Heures** stockées en UTC, affichées en heure de Paris.
- Une branche et une pull request par tâche, fusionnée seulement quand la CI est verte. `main` est la version présentée.

Le détail est dans [`CONTRIBUTING.md`](CONTRIBUTING.md).
