# Projet Clic & Frag (Market) : ce qui est fait, ce qui reste, pourquoi ces choix

Point d'entrée unique du projet. Les détails sont dans les fichiers liés ; ce fichier dit ce qui est fait, ce qui reste et pourquoi on a fait ces choix. Mis à jour le 17 décembre 2026.

## 1. Le projet en bref

- **Sujet :** projet de fin de semestre du MS Data & IA (EFREI). Une plateforme data e-commerce en 4 volets : stockage SQL/NoSQL, Data Lake, plateforme et API, temps réel.
- **Boutique :** Clic & Frag, des souris gaming. 198 produits avec un prix, importés d'une fiche technique communautaire (`data/sources/`).
- **Application :** une boutique pour les visiteurs et les clients, et 6 onglets pour l'équipe interne selon le rôle : Vue d'ensemble, Commandes, Catalogue, Logistique, Observabilité, Accès & rôles.
- **Organisation :** un volet data (lake, Kafka, Spark, Dashboard API, onglets 1, 4 et 5) et un volet plateforme (PostgreSQL, MongoDB, services, Kong, onglets 2, 3 et 6).
- **Rendu :** 18 décembre 2026.
- **Démarrage :** `make up-all` (tout, comptes de test compris : auth-service les crée au démarrage), `make lake` (chaîne batch), `make black-friday` (démo temps réel), `make smoke` (test complet). Sous Windows sans `make`, les commandes `docker compose` équivalentes sont dans le `Makefile`. Détails dans `README.md` et `CONTRIBUTING.md`.

## 2. Ce qui est fait

Tout ce qui suit est dans la branche `main` et vérifié par le test complet sur GitHub Actions (`ci/smoke-test.sh`, environ 150 vérifications sur la plateforme entière, à chaque push). Le tableau « Ce que fait la plateforme » du `README.md` résume chaque volet.

### Volet 1 : stockage

- **PostgreSQL :** un schéma et un rôle par service (auth, orders, inventory, payments), aucun accès croisé, plus un rôle en lecture seule pour le lake. Tables créées par des migrations Alembic propres à chaque service. Commandes partitionnées par mois. Démos EXPLAIN avant et après index. Les écarts au schéma du sujet sont justifiés dans l'ADR-011.
- **MongoDB :** catalogue avec validation stricte du schéma, index (texte, catégorie, `product_id` unique), attributs libres par souris.
- Sauvegarde et restauration (`make backup`, `make restore`).

### Volet 2 : Data Lake

- Delta Lake sur MinIO en 4 zones (raw, staging, curated, consumption), quarantaine avec la raison du rejet, email client remplacé par un hash salé dès staging.
- Catalogue de données : une fiche par table du lake (`data/lake/catalogue/`), vérifié par un test.
- Rapport qualité construit depuis le lake (`docs/qualite-donnees.md`) et indicateurs de performance du pipeline (`docs/performance.md`).
- Bonus « souris similaires » : Spark mélange caractéristiques, co-consultations et co-achats (`docs/recommandations.md`).

### Volet 3 : plateforme et API

- **Kong :** vérifie le JWT (sinon 401), limite les appels, répartit les commandes sur deux instances d'Orders avec des contrôles de santé (ADR-009).
- **Services :** auth (login, refresh à usage unique, comptes de service, utilisateurs), commandes, stock, paiement simulé, catalogue GraphQL avec mutations, Dashboard API. 6 rôles vérifiés dans chaque service (sinon 403) ; un client ne voit que ses commandes.
- **Saga de commande** orchestrée par Orders : prix au catalogue, commande `pending`, réservation du stock, paiement, puis confirmation ou compensation. Idempotency-Key, client résilient (timeout, retry, disjoncteur), reprise automatique après une panne.
- **Événements** par une outbox transactionnelle dans chaque service (ADR-008).

### Volet 4 : temps réel

- Kafka en cluster de 3 brokers KRaft, 3 copies par partition, `min.insync.replicas=2`, `acks=all` : un broker peut tomber sans coupure ni perte (ADR-010, `make kafka-failover`).
- Spark Structured Streaming : KPI par minute et 5 alertes (pic de commandes, paiements échoués, panier abandonné, stock bas, entrepôt plein), publiées dans Kafka, gardées dans le lake et poussées au navigateur en direct.
- Retard Kafka mesuré en secondes et suivi par Prometheus.

### Observabilité et tests

- Prometheus (KPI de performance en règles d'enregistrement, alertes testées avec `promtool`), Grafana (tableau des KPI et tableau « Temps réel par rôle »), traces OpenTelemetry dans Jaeger (un span par étape du Saga), logs JSON dans Loki.
- Tests unitaires de chaque service et de l'interface, test de charge k6 avec 11 règles d'intégrité en SQL, tests de panne (paiement arrêté, Kafka arrêté, un broker arrêté, une instance d'Orders arrêtée) dans le test complet.

## 3. Ce qui reste à faire

Rien : le projet est terminé et a été présenté en soutenance le 18 décembre 2026. La branche `main` est la version présentée.

## 4. Les choix et leurs justifications

Version complète : `docs/architecture/justification.md` et les ADR (`docs/adr/`). Résumé, avec les choix faits depuis.

### Architecture et services

| Choix | Pourquoi | Écarté | Où |
| --- | --- | --- | --- |
| Un service par domaine, chacun avec sa base | Le sujet demande des microservices isolés ; une panne ou un changement reste local | Monolithe | ADR-001, ADR-007 |
| FastAPI (Python) | Une seule langue pour les services et la data, OpenAPI généré | Spring Boot (deuxième langue) | justification §3 |
| Contrats écrits avant le code | Les deux volets travaillent sur la même définition ; des tests vérifient que le code la suit | Documentation écrite après coup | `contracts/` |
| Kit commun copié dans chaque service, avec un test qui vérifie que les copies sont identiques | Chaque service se construit et se déploie seul | Bibliothèque partagée, qui oblige à tout reconstruire | ADR-007 |
| SQLAlchemy + Alembic | Les tables évoluent par migrations versionnées, lancées au démarrage | Scripts SQL lancés une seule fois | ADR-007 |
| Kong en mode sans base | Configuration dans un fichier versionné ; JWT et limite d'appels sans code | Passerelle maison | ADR-005 |
| JWT de 15 min, refresh à usage unique, rôles vérifiés dans chaque service | Kong ne peut pas juger un champ GraphQL ou une règle métier | Tout contrôler dans Kong | justification §3 |
| Rôle client, catalogue public | Précision de l'enseignant : les clients consultent sans compte et se connectent pour commander | Un client capable de lire toutes les commandes, filtré par l'interface | `docs/rbac.md` |
| Saga orchestrée par Orders | Une commande touche trois bases ; le déroulé reste lisible à un seul endroit | Transaction distribuée (2PC) | justification §3 |
| Outbox transactionnelle pour les événements | L'événement et le changement sont écrits ensemble : jamais une commande payée sans son événement, ni l'inverse ; Kafka n'est pas sur le chemin de la requête | Envoyer à Kafka pendant la requête (perdu si Kafka tombe), Debezium (un service de plus) | `app/core/events.py` |
| Reprise du Saga plutôt qu'annulation quand un service est en panne | Une panne courte ne fait perdre aucune vente ; les appels idempotents rendent la reprise sûre | Tout annuler au premier échec | `docs/performance.md` §8 |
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
| Jours et heures de Paris, stockage en UTC | « Aujourd'hui » sur le tableau de bord est le jour français ; les horodatages restent comparables | Tout en UTC | `CONTRIBUTING.md` |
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
| Flux lu avec `fetch()` dans l'interface, historique rechargé après une coupure | `EventSource` ne peut pas envoyer le token que Kong vérifie ; aucune alerte perdue pendant une coupure | Token dans l'URL (il finirait dans les logs) | `ui/README.md` |
| Seuil du pic de commandes à 200 par minute | Le trafic normal fait environ 70, le Black Friday environ 750 | | `data/README.md` |
| Streaming seulement là où l'attente coûte | Le streaming coûte plus cher ; l'analyste et le catalogue n'en ont pas besoin | Tout en streaming | justification §5 |

### Qualité

- Chaque test a été vérifié en cassant le code exprès : il doit échouer.
- Le test complet tourne sur une plateforme neuve à chaque push. Il a trouvé de vrais défauts que les tests unitaires ne voyaient pas, par exemple Kong qui gardait l'ancienne adresse d'un service recréé, ou des alertes enregistrées sans être publiées dans Kafka.
- Une branche et une pull request par étape, fusionnée seulement quand la CI est verte ; `main` est la version présentée.

## 5. Limites assumées

- Un seul nœud pour PostgreSQL, MongoDB et MinIO : pas de haute disponibilité pour ces bases (Kafka a 3 brokers, le service commandes 2 instances).
- Paiement simulé (refus au-delà de 200 €).
- Lecture directe des tables par le rôle analytique au lieu d'une capture de changements.
- Clé JWT partagée (HS256) ; une version suivante utiliserait une paire de clés (RS256).
- Le lake batch se recalcule entièrement à chaque lancement : suffisant à ce volume, à rendre incrémental si les données grossissent.
- Une commande dont le paiement reste en panne longtemps garde son stock réservé jusqu'au retour du service : pas encore de délai maximum suivi d'une annulation.
- Livraison des événements « au moins une fois » : un événement peut partir deux fois après un arrêt brutal du service ; les consommateurs ignorent un `event_id` déjà vu.
