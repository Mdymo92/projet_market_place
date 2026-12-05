# Projet Market : où on en est, ce qui reste, pourquoi ces choix

Point d'entrée unique du projet. Les détails sont dans les fichiers liés ; ce fichier dit ce qui est fait, ce qui reste et pourquoi on a fait ces choix. Mis à jour le 4 décembre 2026 (après le merge de la PR #13).

Philip : commence par la section 3, écrite pour toi.

## 1. Le projet en bref

- **Sujet :** projet de fin de semestre du MS Data & IA (EFREI). Une plateforme data e-commerce avec 5 onglets (Vue d'ensemble, Commandes, Catalogue, Logistique, Observabilité) et 4 volets : stockage SQL/NoSQL, Data Lake, plateforme et API, temps réel.
- **Boutique :** des souris gamer. 198 produits avec un prix, importés d'une fiche technique communautaire (`data/sources/`).
- **Équipe :** Ilyes (volet data : lake, Kafka, Spark, Dashboard API, onglets 1 et 4) et Philip (volet plateforme : PostgreSQL, MongoDB, services, Kong, onglets 2 et 3).
- **Rendu :** 18 décembre 2026.
- **Démarrage :** `make up` (tout), `make seed` (comptes de test), `make lake` (chaîne batch), `make black-friday` (démo temps réel), `make smoke` (test complet). Détails dans `README.md` et `CLAUDE.md`.

## 2. Ce qui est fait

Tout ce qui suit est mergé dans `develop` et vérifié par le test complet sur GitHub Actions (`ci/smoke-test.sh`, 73 vérifications sur la plateforme entière, à chaque push), sauf ce qui est marqué « en revue ».

### Socle

- Dépôt structuré selon le modèle donné par l'enseignant : un dossier autonome par service, `data/`, `ui/`, `ci/` (ADR-007).
- Contrats écrits avant le code : OpenAPI pour chaque service REST, schéma GraphQL du catalogue, schémas JSON des événements Kafka (`contracts/`).
- Docker Compose en trois profils (core, data, obs), Makefile, `.env` pour tous les secrets.
- CI : lint, tests de chaque service, migrations PostgreSQL lancées deux fois sur une vraie base, tests Spark sur un Spark local, construction des images, test complet de la plateforme.

### Volet 1 : stockage

- **PostgreSQL :** un schéma et un rôle par service (auth, orders, inventory, payments), aucun accès croisé, plus un rôle en lecture seule pour le lake. Tables créées par des migrations Alembic propres à chaque service. Commandes partitionnées par mois. Démos EXPLAIN avant et après index.
- **MongoDB :** catalogue avec validation stricte du schéma, index (texte, catégorie, `product_id` unique), compteur de produits.
- Sauvegarde et restauration (`make backup`, `make restore`).

### Volet 3 : plateforme et API

- **Kong :** vérifie le JWT (sinon 401) et limite les appels. Revérifie l'adresse des services toutes les 5 s pour suivre un conteneur recréé. Tourne avec 2 workers (`KONG_NGINX_WORKER_PROCESSES=2`) : avec un worker par cœur, un PC à beaucoup de cœurs dépassait les 384 Mo et les workers étaient tués en boucle (PR #11).
- **Auth :** login, refresh à usage unique, comptes de service, gestion des utilisateurs, inscription client.
- **Contrôle des rôles :** 6 rôles (admin, catalog_manager, analyst, logistics, service_account, customer), vérifiés dans chaque service (sinon 403). Visiteurs sans compte : lecture du catalogue seulement. Un client ne voit et ne crée que ses propres commandes.
- **Services :** stock (entrepôts, taux de remplissage, lignes de stock), commandes (liste et détail), catalogue en lecture (GraphQL).
- **Dashboard API :** KPI du jour, historique, commandes par heure, top produits, stock bas, entrepôts, santé des services, alertes et flux d'alertes en direct, KPI par minute.

### Volet 2 : Data Lake

- **raw :** les événements Kafka en continu, et une copie des tables PostgreSQL à chaque extraction. Rien n'y est jamais modifié.
- **staging :** données typées et vérifiées d'après les contrats, doublons retirés, email client remplacé par un hash salé. Les lignes rejetées vont en quarantaine avec la raison du rejet.
- **curated :** commandes, lignes de commande, stock par jour, sessions des visiteurs, expéditions.
- **consumption :** KPI par jour, commandes par heure, remplissage des entrepôts, top produits.
- Les totaux du lake sont comparés à ceux de PostgreSQL à chaque test complet : ils sont identiques.
- **Catalogue de données :** une fiche par table du lake (56 tables, 5 zones) dans `data/lake/catalogue/` : contenu, grain, source, job, partition, colonnes, contrôles, données personnelles, qui la lit. Un test vérifie que chaque table écrite par un job a sa fiche.

### Volet 4 : temps réel

- KPI par minute calculés directement depuis Kafka, mis à jour toutes les 10 s.
- 5 alertes : pic de commandes, paiements échoués, panier abandonné, stock bas, entrepôt plein. Publiées dans Kafka, gardées dans le lake, poussées au navigateur en direct.
- Latence mesurée au dernier test complet : moins de 1 ms de l'événement à Kafka ; alerte entrepôt immédiate, pic de commandes en environ 1 min, panier abandonné en environ 4 min (voulu, voir section 5).

### Interface (PR #8 et #12)

- Socle React + Vite + TypeScript sur le port 5173 : login par Kong, token en mémoire, onglets affichés selon le rôle.
- Onglet 1 Vue d'ensemble : KPI du jour, commandes par heure, chiffre d'affaires sur 7 jours, top produits, KPI par minute, stock bas et alertes en direct. Les alertes sont triées par gravité, les paniers abandonnés comptés sur une seule ligne pour ne pas noyer les autres. Le KPI « Passage en caisse » compte les sessions qui commencent un paiement (ce n'est pas un taux de commandes payées).
- Onglet 4 Logistique : remplissage des entrepôts, stock bas, alertes entrepôt et stock en direct.
- Onglets 2, 3 et 5 : emplacements vides, affichés aux bons rôles.
- Messages d'alerte écrits en français par le job Spark.
- 27 tests unitaires, et testé sur la vraie plateforme le 4 décembre : KPI, graphiques, top produits, stock bas, Marseille en saturation, alerte `order_spike` reçue en direct pendant un `make black-friday`.

### Dossier (en revue, PR #9)

- `justification.md` complété face au cours : communication entre services (REST ou Kafka, pourquoi pas gRPC), découverte des services, Kafka et le théorème CAP, Lambda plutôt que Kappa, pourquoi pas un data mesh. Le tableau du temps réel suit maintenant le code.
- Le catalogue GraphQL refuse une requête de profondeur supérieure à 5.

### Observabilité

- Prometheus, Grafana (1 tableau), Jaeger, Loki et 4 règles d'alerte démarrent avec `make up`. Tous les services sont suivis par Prometheus.

## 3. Pour Philip : prendre le projet en main

Tout le code est nouveau pour toi : il a été écrit par Ilyes avec un assistant IA, y compris le début de ta partie. Cette section te donne l'ordre de lecture, comment lancer la plateforme, ce qui existe déjà dans tes services et ce qu'il te reste à écrire.

### Lire, dans cet ordre (environ 1 h)

1. Ce fichier, sections 1 et 2 : ce que fait la plateforme.
2. `docs/architecture/architecture.png` puis `docs/architecture/justification.md` : l'architecture et pourquoi.
3. `CLAUDE.md` : les règles du dépôt (contrats d'abord, un rôle PostgreSQL par service, argent en centimes, idempotence, commits). Elles valent pour toi comme pour l'IA.
4. `docs/rbac.md` : les 6 rôles et ce que chacun peut faire.
5. `contracts/` : ce que chaque service promet (OpenAPI, GraphQL, événements Kafka). On écrit le contrat avant le code.
6. `docs/adr/` : les 7 décisions d'architecture, une page chacune.

### Lancer la plateforme

Il faut Docker Desktop. Sous Windows sans `make`, chaque cible du `Makefile` a son équivalent `docker compose` (la commande est écrite sous la cible).

| Étape | Avec make | Sans make (PowerShell) |
| --- | --- | --- |
| Créer `.env` (une fois) | `make env` | `Copy-Item .env.example .env` |
| Tout démarrer | `make up` | `docker compose --profile data --profile obs --profile ui up -d --build` |
| Comptes de test | `make seed` | `docker compose exec auth-service python -m app.seed_users` |
| Chaîne du lake | `make lake` | voir les 4 cibles `lake-*` du `Makefile` |
| Démo temps réel | `make black-friday` | voir la cible du `Makefile` |
| Tests sans Docker | `make test` | voir la cible du `Makefile` |

Comptes de test : `admin@market.local`, `catalog@market.local`, `analyst@market.local`, `logistics@market.local`, et le client `client36@example.com`. Les mots de passe sont dans `.env` (`SEED_*_PASSWORD`).

| Adresse | Quoi |
| --- | --- |
| http://localhost:5173 | L'interface |
| http://localhost:8000 | Kong : toutes les API passent par là (`/v1/...`, avec le JWT) |
| http://localhost:8080 | Kafka UI : voir les topics et les messages |
| http://localhost:9001 | Console MinIO : voir le lake |
| http://localhost:3000 | Grafana |
| http://localhost:16686 | Jaeger (traces) |

### Ta partie : ce qui existe et ce qui reste

Chaque service est dans `services/<nom>-service/`, avec les mêmes couches : `routers` (les routes, rien d'autre) → `services` (les règles métier) → `repositories` (seuls à toucher la base). Les routes encore à écrire existent déjà avec leurs droits : elles répondent 501 (`NotImplementedYet`). Le commentaire en haut de chaque fichier `app/services/*.py` décrit ce qu'il faut faire.

| Service | Déjà fait | À écrire | Fichier de départ |
| --- | --- | --- | --- |
| auth | Login, refresh, comptes de service, utilisateurs, inscription client | Rien | |
| stock | Entrepôts, remplissage, lignes de stock | Modifier une ligne, réserver (tout ou rien, idempotent), libérer, confirmer ; événement `stock_changed` à chaque changement | `services/stock-service/app/services/stock_service.py` |
| payment | La règle de refus (au-delà de 200 €) | Enregistrer le paiement (idempotent), lister les paiements d'une commande ; événement `payment_*` | `services/payment-service/app/services/payment_service.py` |
| orders | Liste et détail, un client ne voit que ses commandes | Le Saga : prix → réservation → paiement → confirmation ou libération ; journal `saga_log` ; événements `order_*` | `services/orders-service/app/services/order_service.py` |
| catalog | Lecture GraphQL (la limite de profondeur à 5 est dans la PR #9, encore ouverte) | Créer, modifier, archiver, supprimer un produit ; événement `product_updated` | `services/catalog-service/app/services/product_service.py` |
| interface | Socle, onglets 1 et 4 | Onglets 2 Commandes et 3 Catalogue, sur le modèle de `ui/src/pages/Logistics.tsx` ; appels par `ui/src/api.ts` | `ui/README.md` |

Aucun service ne publie encore dans Kafka : le producteur est à ajouter (topics et clés dans les commentaires des fichiers ci-dessus, format dans `contracts/events/`). Un appel d'un service à un autre passe toujours par `app.clients.resilience.ResilientClient`.

### Comment on travaille

- Une branche depuis `develop`, une PR vers `develop`, relue par l'autre. `main` est la version présentée.
- Contrat d'abord : une nouvelle route ou un nouveau champ commence dans `contracts/`. Les tests de contrat vérifient que le code le suit.
- Une nouvelle colonne : une révision Alembic dans le service (`alembic revision -m "..."`), jamais une modification de `db/postgres/init`.
- Le kit commun (`core/`, `security/`, `exceptions/`, `clients/resilience.py`) se modifie dans `services/orders-service`, puis `python scripts/sync_service_kit.py` le recopie partout.
- La CI lance le test complet de la plateforme (`ci/smoke-test.sh`) à chaque push : une PR n'est mergée que verte.

### Ce que le lake attend de tes services

Le lake lit tes tables PostgreSQL et tes événements Kafka. Le catalogue de données (`data/lake/catalogue/`) décrit exactement ce qu'il en fait. Quatre règles :

1. **Événements conformes aux contrats.** Le lake et les alertes lisent chaque topic avec le schéma de `contracts/events/`. Un événement non conforme (champ obligatoire absent, `event_type` hors liste, montant négatif) n'est pas perdu : il part en quarantaine (`quarantine/events/<topic>`) avec la raison, mais il ne compte nulle part. Les topics : `orders`, `payments`, `inventory`, `product_updated`.
2. **Les champs dont les alertes ont besoin.** `order_created` et `order_paid` avec `total_cents` (KPI par minute, pic de commandes) ; `payment_failed` (paiements échoués) ; `stock_reserved`, `stock_released`, `stock_committed`, `stock_adjusted` avec `warehouse_id`, `delta` et `quantity_after` (stock bas, entrepôt plein). Détail : fiches `staging/events/*` dans `data/lake/catalogue/staging.md`.
3. **Préviens Ilyes avant de changer une des 8 tables lues par le lake** (`orders.customers`, `orders.orders`, `orders.order_items`, `orders.saga_log`, `inventory.warehouses`, `inventory.stock`, `inventory.reservations`, `payments.payments`). Une colonne ajoutée ou renommée fait échouer l'extraction de cette table tant que le job n'est pas adapté. Une nouvelle table n'entre dans le lake que si on l'ajoute à `data/spark/jobs/batch_postgres_to_raw.py`.
4. **Statuts de commande.** Le chiffre d'affaires compte les commandes `paid`, `preparing` et `delivered`. Un nouveau statut ne compterait pas : préviens Ilyes.

### Relire ce qui est déjà mergé

Les PR #1 à #13 sont dans `develop` sans ta relecture. Plutôt que de relire PR par PR, relis par partie, en commençant par la tienne : les services ci-dessus, `db/postgres/`, `services/catalog-service/mongo/`, `gateway/` (configuration de Kong). La PR #9 (dossier et profondeur GraphQL) est encore ouverte : elle touche ton catalogue, relis-la et merge-la en premier.

## 4. Ce qui reste à faire

Suivi détaillé, avec les statuts à jour : le tableau partagé « Market : suivi des étapes ».

| Étape | Qui | Pour le |
| --- | --- | --- |
| Prendre le projet en main et relire le code mergé (section 3) | Philip | 6 déc. |
| Relire et merger la PR #9 (dossier, profondeur GraphQL) | Philip | 5 déc. |
| Stock : modifier une ligne, réserver, libérer, confirmer | Philip | 5 déc. |
| Paiement simulé : routes `/v1/payments` (la règle de décision existe) | Philip | 5 déc. |
| Saga de commande : prix, réservation, paiement, confirmation ou compensation | Philip | 7 déc. |
| Événements Kafka publiés par les services (commandes, paiements, stock) | Philip | 8 déc. |
| Catalogue : créer, modifier, archiver, supprimer un produit | Philip | 8 déc. |
| Rapport qualité lisible (comptes de `staging/_runs` et quarantaine) | Ilyes | 8 déc. |
| Présenter la mesure de latence | Ilyes | 11 déc. |
| Onglets 2 Commandes et 3 Catalogue | Philip | 13 déc. |
| Onglet 5 Observabilité | Les deux | 14 déc. |
| Tableaux Grafana par volet, traces du Saga dans Jaeger | Les deux | 14 déc. |
| Dossier final (à partir de `justification.md` et de ce fichier) | Les deux | 16 déc. |
| Slides et répétition de la démo | Les deux | 17 déc. |
| Rendu | Les deux | 18 déc. |

Deux points à garder en tête :

- Les PR #1 à #13 ont été mergées sans relecture de Philip, qui doit quand même les relire (section 3).
- Tant que le Saga n'existe pas, aucune commande, aucun paiement et aucun mouvement de stock n'arrive dans Kafka : le générateur n'envoie que des clics et des expéditions. Les alertes de paiement et de stock bas sont prêtes mais ne se déclencheront qu'avec le Saga.

## 5. Les choix et leurs justifications

Version complète : `docs/architecture/justification.md` et les ADR (`docs/adr/`). Résumé, avec les choix faits depuis.

### Architecture et services

| Choix | Pourquoi | Écarté | Où |
| --- | --- | --- | --- |
| Un service par domaine, chacun avec sa base | Le sujet demande des microservices isolés ; une panne ou un changement reste local | Monolithe | ADR-001, ADR-007 |
| FastAPI (Python) | Une seule langue pour les services et la data, OpenAPI généré | Spring Boot (deuxième langue) | justification §3 |
| Contrats écrits avant le code | Les deux équipiers et l'IA travaillent sur la même définition ; des tests vérifient que le code la suit | Documentation écrite après coup | `contracts/` |
| Kit commun copié dans chaque service, avec un test qui vérifie que les copies sont identiques | Chaque service se construit et se déploie seul | Bibliothèque partagée, qui oblige à tout reconstruire | ADR-007 |
| SQLAlchemy + Alembic | Les tables évoluent par migrations versionnées, lancées au démarrage | Scripts SQL lancés une seule fois | ADR-007 |
| Kong en mode sans base | Configuration dans un fichier versionné ; JWT et limite d'appels sans code | Passerelle maison | ADR-005 |
| JWT de 15 min, refresh à usage unique, rôles vérifiés dans chaque service | Kong ne peut pas juger un champ GraphQL ou une règle métier | Tout contrôler dans Kong | justification §3 |
| Rôle client, catalogue public | Précision de l'enseignant : les clients consultent sans compte et se connectent pour commander | Un client capable de lire toutes les commandes, filtré par l'interface | `docs/rbac.md` |
| Saga orchestrée par Orders | Une commande touche trois bases ; le déroulé reste lisible à un seul endroit | Transaction distribuée (2PC) | justification §3 |
| Idempotency-Key, client résilient (timeout, retry, disjoncteur) | Un retry ne crée pas deux commandes ; un service lent ne bloque pas les autres | | ADR-005 |

### Données

| Choix | Pourquoi | Écarté | Où |
| --- | --- | --- | --- |
| PostgreSQL pour commandes, stock, paiements | Transactions, contraintes, verrous pour ne jamais vendre un stock absent | | ADR-001 |
| MongoDB pour le catalogue | Les caractéristiques varient d'une souris à l'autre | Colonnes JSON en SQL | ADR-002 |
| Rôle en lecture seule pour le lake | Le lake lit les tables sans pouvoir les modifier ; jamais le schéma auth | Capture de changements (Debezium), plus lourde | ADR-003 |
| Delta Lake sur MinIO, 4 zones | Historique, écritures sûres, MERGE ; MinIO remplace S3 en local | Fichiers Parquet seuls | ADR-004 |
| raw jamais modifié, copies ajoutées à chaque extraction | On peut tout recalculer depuis raw | Écraser les copies | `data/lake/README.md` |
| Vérifications tirées des contrats | Le lake suit les contrats sans recopier les schémas | Schémas écrits dans le job | `data/lake/README.md` |
| Quarantaine avec la raison du rejet | Rien n'est perdu sans trace : lu = valide + quarantaine + doublons | Supprimer les lignes invalides | `data/lake/README.md` |
| Email client remplacé par un hash salé dès staging | RGPD : la donnée personnelle reste dans raw seulement ; le même client garde le même hash | Garder l'email, ou un hash sans sel (devinable) | `data/lake/README.md` |
| Jours et heures de Paris, stockage en UTC | « Aujourd'hui » sur le tableau de bord est le jour français ; les horodatages restent comparables | Tout en UTC | `CLAUDE.md` |
| Chiffre d'affaires = commandes payées, en préparation ou livrées | Une commande en attente ou au paiement refusé ne rapporte rien | Compter toutes les commandes | `data/lake/README.md` |
| La Dashboard API lit le lake avec `deltalake`, sans Spark | Réponse en quelques ms, pas de Spark dans un service web | Lancer Spark à chaque requête | `data/README.md` |
| Stock en direct par l'API Stock, avec le token de l'utilisateur | Isolation des données : jamais la base d'un autre service | Lire la table de stock | `data/README.md` |

### Temps réel

| Choix | Pourquoi | Écarté | Où |
| --- | --- | --- | --- |
| Kafka en mode KRaft | Le standard ; plus besoin de ZooKeeper | RabbitMQ (pas de relecture) | ADR-006 |
| Spark Structured Streaming lit Kafka directement | Les alertes n'attendent pas le lake | Calculer les alertes depuis le lake | `data/README.md` |
| Fenêtres d'une minute sur l'heure de l'événement, marge de 2 min pour les retards | Un événement en retard compte dans la bonne minute | Heure de traitement | `data/README.md` |
| Panier abandonné : 2 min sans activité, clients identifiés seulement | Ce sont les seuls que la boutique peut relancer ; 2 min pour que la démo soit visible (30 min en production) | Alerter pour tous les visiteurs | `data/README.md` |
| Identifiant d'alerte fixe, publication dans Kafka avant l'écriture dans le lake | Une alerte rejouée n'apparaît pas deux fois ; une alerte n'est jamais gardée sans être publiée | Identifiant aléatoire | `data/README.md` |
| Alertes poussées au navigateur en Server-Sent Events | Un sens suffit (serveur vers navigateur), passe par Kong, reconnexion automatique | WebSocket (deux sens, inutile ici), rafraîchir la page | `data/README.md` |
| Flux lu avec `fetch()` dans l'interface, historique rechargé après une coupure | `EventSource` ne peut pas envoyer le token que Kong vérifie ; aucune alerte perdue pendant une coupure | Token dans l'URL (il finirait dans les logs) | PR #8, `ui/README.md` |
| Seuil du pic de commandes à 200 par minute | Le trafic normal fait environ 70, le Black Friday environ 750 | | `data/README.md` |
| Streaming seulement là où l'attente coûte | Le streaming coûte plus cher ; l'analyste et le catalogue n'en ont pas besoin | Tout en streaming | justification §5 |

### Qualité et travail avec l'IA

- Chaque test écrit par l'IA a été vérifié en cassant le code exprès : il doit échouer. Les cas sont notés dans `docs/ai-usage.md`.
- Le test complet tourne sur une plateforme neuve à chaque push. Il a trouvé de vrais défauts que les tests unitaires ne voyaient pas, par exemple Kong qui gardait l'ancienne adresse d'un service recréé, ou des alertes enregistrées sans être publiées dans Kafka.
- Commits au nom de chaque équipier, une PR par étape, mergée dans `develop` ; `main` sera la version présentée.

## 6. Limites assumées

- Un seul nœud pour PostgreSQL, Kafka et MinIO : pas de haute disponibilité.
- Paiement simulé (refus au-delà de 200 €).
- Lecture directe des tables par le rôle analytique au lieu d'une capture de changements.
- Clé JWT partagée (HS256) ; une version suivante utiliserait une paire de clés (RS256).
- Le lake batch se recalcule entièrement à chaque lancement : suffisant à ce volume, à rendre incrémental si les données grossissent.
- Sans le Saga, une partie des alertes ne peut pas encore se déclencher (voir section 4).
