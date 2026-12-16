# Projet Clic & Frag (Market) : où on en est, ce qui reste, pourquoi ces choix

Point d'entrée unique du projet. Les détails sont dans les fichiers liés ; ce fichier dit ce qui est fait, ce qui reste et pourquoi on a fait ces choix. Mis à jour le 4 décembre 2026.

## 1. Le projet en bref

- **Sujet :** projet de fin de semestre du MS Data & IA (EFREI). Une plateforme data e-commerce avec 5 onglets (Vue d'ensemble, Commandes, Catalogue, Logistique, Observabilité) et 4 volets : stockage SQL/NoSQL, Data Lake, plateforme et API, temps réel.
- **Boutique :** des souris gamer. 198 produits avec un prix, importés d'une fiche technique communautaire (`data/sources/`).
- **Équipe :** Ilyes (volet data : lake, Kafka, Spark, Dashboard API, onglets 1 et 4) et Philip (volet plateforme : PostgreSQL, MongoDB, services, Kong, onglets 2 et 3).
- **Rendu :** 18 décembre 2026.
- **Démarrage :** `make up` (tout, comptes de test compris : auth-service les crée au démarrage), `make lake` (chaîne batch), `make black-friday` (démo temps réel), `make smoke` (test complet). Détails dans `README.md` et `CLAUDE.md`.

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

- **Kong :** vérifie le JWT (sinon 401) et limite les appels. Revérifie l'adresse des services toutes les 5 s pour suivre un conteneur recréé.
- **Auth :** login, refresh à usage unique, comptes de service, gestion des utilisateurs, inscription client.
- **Contrôle des rôles :** 6 rôles (admin, catalog_manager, analyst, logistics, service_account, customer), vérifiés dans chaque service (sinon 403). Visiteurs sans compte : lecture du catalogue seulement. Un client ne voit et ne crée que ses propres commandes.
- **Services :** stock (entrepôts, taux de remplissage, lignes de stock), commandes (liste et détail), catalogue en lecture (GraphQL).
- **Dashboard API :** KPI du jour, historique, commandes par heure, top produits, stock bas, entrepôts, santé des services, alertes et flux d'alertes en direct, KPI par minute.

### Saga de commande, événements, charge et pannes (PR 18)

- **Stock :** réservation tout ou rien sous verrou (`SELECT … FOR UPDATE`, toujours dans le même ordre), libération, confirmation, mise à jour d'une ligne.
- **Paiement simulé :** refusé au-delà de 200 €, gardé même refusé, jamais débité deux fois pour la même clé.
- **Saga orchestré par le service commandes :** prix du catalogue, commande `pending`, réservation, paiement, puis confirmation (`paid`) ou compensation (stock remis, `payment_failed`) ; pas assez de stock donne `cancelled` et 409. Chaque étape est dans la trace de la commande (`GET /v1/orders/{id}`) et dans Jaeger.
- **Panne d'un service pendant une commande :** réponse 503 rapide, la commande reste `pending`, et une tâche de fond la termine quand le service revient (appels idempotents, statut final écrit une seule fois).
- **Événements Kafka** (commandes, paiements, stock) par une table outbox dans chaque service, écrite dans la même transaction que le changement : Kafka en panne ne fait échouer aucune commande et ne perd aucun événement. Les alertes de paiements refusés et de stock bas se déclenchent maintenant.
- **Test de charge** (`make load`, k6) puis 11 règles d'intégrité en SQL, et **tests de panne** (paiement arrêté, Kafka arrêté) dans le test complet : résultats dans `docs/performance.md`, sections 7 et 8.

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
- Latence mesurée au dernier test complet : moins de 1 ms de l'événement à Kafka ; alerte entrepôt immédiate, pic de commandes en environ 1 min, panier abandonné en environ 4 min (voulu, voir section 4).

### Interface (en revue, PR #8)

- Socle React + Vite + TypeScript sur le port 5173 : login par Kong, token en mémoire, onglets affichés selon le rôle.
- Onglet 1 Vue d'ensemble : KPI du jour, commandes par heure, chiffre d'affaires sur 7 jours, top produits, KPI par minute, stock bas et alertes en direct.
- Onglet 4 Logistique : remplissage des entrepôts, stock bas, alertes entrepôt et stock en direct.
- Onglets 2, 3 et 5 : emplacements vides, affichés aux bons rôles.
- Testé avec une fausse passerelle et 24 tests unitaires, **pas encore sur la vraie plateforme** : à vérifier avec `make up`, `make seed`, `make lake`, puis `make black-friday`.

### Dossier (en revue, PR #9)

- `justification.md` complété face au cours : communication entre services (REST ou Kafka, pourquoi pas gRPC), découverte des services, Kafka et le théorème CAP, Lambda plutôt que Kappa, pourquoi pas un data mesh. Le tableau du temps réel suit maintenant le code.
- Le catalogue GraphQL refuse une requête de profondeur supérieure à 5.

### Observabilité

- Prometheus, Grafana (1 tableau), Jaeger, Loki et 4 règles d'alerte démarrent avec `make up`. Tous les services sont suivis par Prometheus.

## 3. Ce qui reste à faire

Suivi détaillé, avec les statuts à jour : le tableau partagé « Market : suivi des étapes ».

| Étape | Qui | Pour le |
| --- | --- | --- |
| Relire et merger la PR #8 (interface, onglets 1 et 4) après un essai sur la vraie plateforme | Ilyes, relu par Philip | 5 déc. |
| Relire et merger la PR #9 (dossier, profondeur GraphQL) | Philip | 5 déc. |
| Catalogue : créer, modifier, archiver, supprimer un produit | Philip | 8 déc. |
| Rapport qualité lisible (comptes de `staging/_runs` et quarantaine) : `docs/qualite-donnees.md`, en revue | Ilyes | 8 déc. |
| Relire le catalogue de données (`data/lake/catalogue/`) | Philip | 11 déc. |
| Présenter la mesure de latence | Ilyes | 11 déc. |
| Onglets 2 Commandes et 3 Catalogue | Philip | 13 déc. |
| Onglet 5 Observabilité | Les deux | 14 déc. |
| Tableaux Grafana par volet (les spans du Saga sont déjà dans Jaeger) | Les deux | 14 déc. |
| Dossier final (à partir de `justification.md` et de ce fichier) | Les deux | 16 déc. |
| Slides et répétition de la démo | Les deux | 17 déc. |
| Rendu | Les deux | 18 déc. |

Deux points à garder en tête :

- Les PR #1 à #7 ont été mergées sans relecture de Philip, qui doit quand même les relire.
- Les onglets 1 et 4 sont écrits (PR #8) mais n'ont jamais tourné sur la vraie plateforme.

## 4. Les choix et leurs justifications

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

## 5. Limites assumées

- Un seul nœud pour PostgreSQL, Kafka et MinIO : pas de haute disponibilité.
- Paiement simulé (refus au-delà de 200 €).
- Lecture directe des tables par le rôle analytique au lieu d'une capture de changements.
- Clé JWT partagée (HS256) ; une version suivante utiliserait une paire de clés (RS256).
- Le lake batch se recalcule entièrement à chaque lancement : suffisant à ce volume, à rendre incrémental si les données grossissent.
- Une commande dont le paiement reste en panne longtemps garde son stock réservé jusqu'au retour du service : pas encore de délai maximum suivi d'une annulation.
- Livraison des événements « au moins une fois » : un événement peut partir deux fois après un arrêt brutal du service ; les consommateurs ignorent un `event_id` déjà vu.
