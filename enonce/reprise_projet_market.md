# Projet Market : dossier de reprise

*Certification RNCP40875, Bloc 1, épreuve EC1 (MS Data & Generative AI Engineering). Rendu prévu le dimanche 13 décembre 2026.*

Sources lues : `Projet_final_Market.docx` (énoncé complet), `Market.pptx` (13 diapos « onglet par onglet »), `Fiche épreuve Bloc 1 - EC1.pdf`, `RNCP40875 - Grilles d'évaluation Bloc 1.pdf`, `RNCP40875 - Bloc 1 - Epreuve Certifiante EC1.pdf` (capture Moodle, 28 critères), les images `architecture.png`, `python_dossier.png`, `service_spring_boot.png`, la maquette `market-dashboard-reactif.html` et le dossier `dataset/`. Le dépôt GitHub d'Ilyes n'a pas encore été consulté : l'état « fait / à faire » des tickets est donc à confirmer.

Les dossiers `archives/` et `documentation_lue/` contiennent exactement les mêmes fichiers que la racine (vérifié par empreinte md5) : ce sont des doublons.

---

## Partie 1. Résumé détaillé de l'énoncé

### 1.1 Le cadre : une épreuve certifiante, pas un simple TP

Le projet Market est l'épreuve certifiante du Bloc 1 (« Construire, superviser et développer une architecture de stockage et de traitement de données ») du titre RNCP40875 « Expert en ingénierie des données », délivré par l'Efrei. Il se fait en équipe, mais la note est individualisée. Il valide huit compétences, de C1.1 à C2.4 :

- **C1.1** concevoir une base relationnelle répondant au besoin d'un client ou d'une gouvernance ;
- **C1.2** concevoir une base non relationnelle pour des données semi-structurées ou non structurées ;
- **C1.3** construire un Data Lake qui respecte la sécurité et la protection des données ;
- **C1.4** architecturer une infrastructure scalable et résiliente (haute disponibilité) ;
- **C2.1** créer une API qui rend les données accessibles et fait communiquer les services ;
- **C2.2** implémenter un système distribué de streaming ;
- **C2.3** transformer des données issues de sources différentes ;
- **C2.4** optimiser la performance des pipelines.

La fiche épreuve fixe la pondération : **dossier écrit 40 %**, **passage devant le jury 60 %**. La soutenance dure 30 minutes : 10 minutes de présentation, 15 minutes d'échange avec le jury, 5 minutes de délibération. L'énoncé Word parle, lui, de « 20 à 30 minutes » avec démonstration live : il faut donc préparer une démo courte et très bien rodée. Le jury doit aussi vérifier que chaque candidat comprend les concepts, d'où la dernière consigne de la checklist : « Chacun sait expliquer l'ensemble du projet ».

### 1.2 Le contexte métier

Market est un e-commerçant fictif, multi-domaines (catalogue, commandes, paiement, logistique, relation client). Il traite plusieurs millions d'événements par jour : clics, recherches, commandes, retours. Aujourd'hui, ses données vivent dans des bases relationnelles cloisonnées par domaine, le reporting est fait en batch à J+1 et il n'existe aucune vision temps réel.

La direction data demande à chaque équipe, jouant le rôle d'une « squad data engineering », de concevoir une nouvelle plateforme capable de :

1. unifier le stockage transactionnel (OLTP) et analytique de tous les domaines ;
2. exposer les données aux équipes internes (BI, marketing, logistique) par des API documentées ;
3. détecter et réagir en quasi temps réel aux événements critiques : rupture de stock, pic de fraude, panier abandonné ;
4. absorber les pics de charge (soldes, Black Friday) sans dégradation.

Le livrable attendu est double : une **architecture argumentée** et un **prototype fonctionnel**, défendus devant un jury qui jouera la contradiction. L'énoncé insiste sur la capacité à **arbitrer entre plusieurs architectures** et à défendre ces choix.

### 1.3 L'application à construire : 5 onglets

L'exemple concret est une application interne « Market » à 5 onglets. Une maquette HTML interactive est fournie (`market-dashboard-reactif.html`), avec des données simulées en JavaScript et un sélecteur de rôle. Le point central de l'énoncé : **le jury vérifiera que ce que l'écran affiche vient vraiment des bases, des API et du flux Kafka, et non de chiffres écrits à la main.** La maquette doit donc être rebranchée sur la vraie plateforme.

| Onglet | Ce que l'écran montre | Ce qu'il faut construire derrière | Ce qu'il faut montrer au jury |
|---|---|---|---|
| 1. Vue d'ensemble | Commandes du jour, CA, panier moyen, taux de rupture ; courbe des commandes par heure ; produits bientôt en rupture ; alertes en direct | Événements envoyés dans Kafka, agrégats par fenêtre de temps avec Spark Streaming, détection d'alertes, stock lu via l'API Stock, une API qui sert le tout | Une alerte qui apparaît en direct, puis une reprise sans perte après une panne volontaire |
| 2. Commandes | Commandes récentes (référence, client, montant, date) et statut (payée, en préparation, paiement en échec, livrée) | Tables customers, orders, order_items dans PostgreSQL ; API REST de création et lecture ; commande atomique ; Saga qui rend le stock si le paiement échoue ; timeout, retry, circuit breaker | Une commande payée, une commande refusée avec stock rendu, puis le circuit breaker qui s'ouvre quand le service Stock est arrêté |
| 3. Catalogue | Fiches produits (nom, catégorie, prix, stock) et caractéristiques propres à chaque produit | Collection MongoDB avec index texte (nom, description) et index catégorie ; CRUD complet en GraphQL ; formulaire de saisie ; lien product_id avec le stock ; archivage (pas de suppression) d'un produit déjà commandé ; ADR | Créer un produit via le formulaire, le modifier, le relire en GraphQL, et présenter l'ADR |
| 4. Logistique | Entrepôts et taux de remplissage ; statut normal ou saturation proche | Données de stock et de livraison via Kafka ; rangement dans le Data Lake (raw, staging, curated, consumption) ; Delta Lake ou Iceberg ; Spark ; taux de remplissage = stock ÷ capacité, alerte au-dessus de 90 % ; contrôle qualité | Les 4 zones, le catalogue de données, et un retour à une version antérieure (time-travel) |
| 5. Observabilité | Santé de chaque service (gateway, commandes, catalogue, paiement, Kafka) : latence, taux d'erreur ou débit, statut OK ou dégradé | Métriques Prometheus dans chaque service, dashboard Grafana, traces OpenTelemetry, logs lisibles, alerte sur service dégradé | Un service arrêté volontairement qui passe en « dégradé » dans Grafana |

### 1.4 L'architecture cible

La plateforme est découpée en cinq couches : sources (événements et transactions), ingestion et streaming (Kafka et Spark Structured Streaming), stockage (PostgreSQL et MongoDB pour l'OLTP, Lakehouse pour l'analytique), plateforme de services et d'API (microservices, gateway, résilience, observabilité), et consommateurs (dashboards, applications internes, alertes).

Le découpage proposé comporte **4 microservices plus un service Auth en bonus**, chacun propriétaire de ses données :

| Service | Rôle | Données | Appelle |
|---|---|---|---|
| orders-api (:8001) | Crée et lit les commandes, orchestre les autres | PostgreSQL, schéma `orders` (customers, orders, order_items) | Catalogue (prix), Stock (réservation), Paiement |
| inventory-api (:8002) | Quantités et entrepôts, réserve et rend du stock | PostgreSQL, schéma `inventory` (stock, warehouses) | aucun |
| payments-api (:8003) | Encaisse une commande, idempotent, **refuse au-dessus de 200 €** | PostgreSQL, schéma `payments` | aucun |
| catalog-api (:8004) | Produits, prix, attributs variables, GraphQL | MongoDB, collection `catalog` | Stock (création du stock d'un nouveau produit) |
| auth-api (:8005, bonus) | Login, émission du JWT, rôles | PostgreSQL, schéma `auth` (users, roles, user_roles) | aucun |

Devant eux, une **API gateway** (NGINX sur :8080 dans l'exemple, ou Kong, Traefik) route `/api/...`, vérifie le JWT et limite le débit. En bas, un **producteur** simule les clics et achats, les pousse dans un topic Kafka `clickstream-events`, un **consommateur** Spark calcule des fenêtres de 30 secondes et lève les alertes, puis écrit dans le Data Lake (Parquet ou Delta, raw vers curated). Le consommateur lit le stock via l'API Stock et non directement dans sa base.

Conséquences explicites de ce découpage :

- un seul serveur PostgreSQL, mais **un schéma et un rôle SQL par service** (orders_svc, inventory_svc, payments_svc, auth_svc) : un service ne peut pas lire les tables d'un autre ;
- **aucune clé étrangère entre services** : `product_id` et `order_id` sont des liens applicatifs que le code doit vérifier ;
- **aucune jointure entre services** : pour afficher le nom d'un produit dans une commande, il faut appeler l'API Catalogue ;
- une commande touche 3 services : si le paiement échoue, le stock réservé est rendu (**pattern Saga**) ; si la même demande arrive deux fois, elle ne réserve qu'une fois (**idempotence**) ;
- **les prix sont en centimes** dans les deux bases ;
- les clients du site (`orders.customers`) et les utilisateurs internes (`auth.users`) sont deux notions distinctes, sans lien.

L'arborescence de dépôt recommandée (`architecture.png`) est un mono-repo : `contracts/` (OpenAPI, GraphQL, schémas d'événements Kafka), `services/` (un dossier par service), `data/` (Kafka, Spark Streaming, Lakehouse, API Dashboard), `gateway/`, `observability/`, `docs/` (ADR, schémas, dossier technique), `ci/`, `ui/` (l'application 5 onglets, qui n'appelle que la gateway), `docker-compose.yml`, `.env.example`, `README.md`. Les deux autres images montrent la même structure interne d'un service en Python (FastAPI, SQLAlchemy, Alembic, httpx, PyJWT, pytest) et en Spring Boot : ce sont des équivalents présentés par le cours, pas une contrainte. Le choix Python de l'équipe est donc cohérent ; il suffit de ne pas mélanger les deux.

### 1.5 Les quatre volets, en détail

**Volet 1, stockage SQL et NoSQL.** Modéliser le socle transactionnel, choisir au moins un moteur relationnel et un moteur NoSQL et le justifier par un ADR chacun. Ajouter des index et montrer une requête avant et après avec `EXPLAIN`. Partitionner les grosses tables (par exemple les commandes par date). Prévoir une sauvegarde et **tester une restauration**. Protéger l'intégrité : clés étrangères, contraintes CHECK sur quantités et montants, transactions (une commande s'enregistre en entier ou pas du tout). Côté MongoDB : un document par produit, champ `attributes` variable selon la catégorie (autonomie d'un casque, pointure d'une chaussure, puissance d'un chargeur), champ `status` active/inactive, `product_id` attribué par l'application et unique, index texte sur (name, description) et index simple sur category.

**Volet 2, Data Lake et Lakehouse.** Stocker les fichiers dans un stockage objet (MinIO ou S3), pas dans un dossier local. Créer 4 zones : raw, staging, curated, consumption, et expliquer quand une donnée passe de l'une à l'autre. Utiliser Delta Lake ou Iceberg pour l'historique et l'atomicité, et **montrer un time-travel**. Transformer avec Spark. Contrôler la qualité automatiquement (pas de valeur vide, pas de doublon, valeurs plausibles) et mettre les lignes en erreur de côté. Tenir un catalogue de données (origine, responsable, date de mise à jour). **Pseudonymiser l'email client dès la zone staging.** Livrables : pipeline batch et streaming qui tourne, schéma des zones, catalogue, rapport de qualité.

**Volet 3, plateforme et API.** Au moins 3 microservices avec leurs propres données. Au moins deux API, **une REST et une GraphQL, contract-first** (le contrat OpenAPI ou le schéma GraphQL est écrit avant le code) et versionnées (`/v1`). Une API gateway qui vérifie l'appelant et limite les appels. Résilience : timeout, retry, circuit breaker, bulkhead, avec **démonstration du circuit breaker qui s'ouvre**. Saga et idempotence. Observabilité : Prometheus, Grafana, OpenTelemetry, logs lisibles. Le tout lancé avec docker-compose.

**Volet 4, temps réel.** Spark Structured Streaming lit Kafka, regroupe par fenêtres, garde un état, utilise un watermark. Checkpoint pour **repartir après un arrêt sans perte ni doublon, démontré en direct**. Viser l'exactly-once, ou expliquer le niveau de garantie choisi. Au moins un cas d'usage : rupture de stock proche, pic de fraude ou panier abandonné, avec l'alerte visible dans le tableau de bord. Surveiller le flux : messages par seconde, lag, erreurs.

**Pour tout le projet.** Aucun secret dans le dépôt (`.env` hors Git, `.env.example` versionné). API protégées par identification. Tests (unitaires, API, parcours complet) lancés automatiquement à chaque commit (CI). **Tout démarre avec une seule commande**, expliquée dans le README.

### 1.6 Authentification, autorisation et rôles

L'énoncé consacre une section entière à la sécurité des API. L'utilisateur se connecte via `POST /v1/auth/login` ; le mot de passe est stocké haché (bcrypt ou argon2) ; le service renvoie un JWT valable 15 minutes (contenant `sub`, `roles`, `exp`, mais jamais de donnée sensible) et un jeton de renouvellement. Chaque appel porte `Authorization: Bearer <jeton>`. La gateway vérifie signature et expiration (401 sinon) ; chaque service compare le rôle au droit demandé (403 sinon). Les appels entre services passent par un compte technique au rôle limité. REST et GraphQL utilisent le même jeton ; en GraphQL, le contrôle se fait sur chaque requête ou mutation. La sécurité est déclarée dans les contrats (`securitySchemes` OpenAPI). Chaque refus 401 ou 403 est journalisé.

Cinq rôles RBAC sont définis : `admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`, avec une matrice des droits précise (par exemple `analyst` peut lire `GET /v1/orders` mais reçoit 403 sur `POST /v1/orders`). Dans le code : tables users, roles, user_roles dans un schéma `auth`, et un décorateur réutilisable du type `@require_role("analyst", "admin")`. Il ne faut pas confondre les rôles PostgreSQL (qui protègent les tables) et les rôles applicatifs (qui protègent les API). **À montrer : un appel sans jeton (401), un jeton expiré (401), un mauvais rôle (403), le bon rôle (200 ou 201), au moins trois rôles, la matrice et les contrats OpenAPI sécurisés.** Les diapos qualifient Auth de « bonus », mais l'énoncé exige que les API demandent une identification et la grille note l'authentification : il faut le traiter comme obligatoire.

### 1.7 Où le temps réel est-il vraiment utile ?

L'énoncé rappelle que le streaming coûte cher et doit être réservé là où l'attente se paie. Il relie chaque rôle à son besoin : paiement et antifraude (adéquation très forte, p99 < 2 s, zéro doublon, reprise < 30 s), exploitation admin (forte, lag < 1 000 messages, alerte < 10 s), logistique (forte, fenêtres glissantes d'une minute, partitionnement Kafka par `warehouse_id`, p95 < 5 s), analyste BI (moyenne, micro-batch de 30 s à 1 min, fenêtre de session de 30 min pour les paniers, fraîcheur < 60 s, API p95 < 500 ms, compaction des petits fichiers Delta), catalog_manager (faible, une API classique suffit). La démo doit porter sur le rôle le plus justifié (logistique ou paiement), avec au moins deux indicateurs par rôle dans Grafana, et la preuve qu'une action d'optimisation les fait bouger (plus de partitions, donc moins de lag). Pour les rôles « moyenne » ou « faible », il faut dire pourquoi on n'a pas fait de streaming : c'est un arbitrage, pas un oubli.

### 1.8 Les ADR

Au moins un ADR par volet, une page maximum, avec : titre et statut, contexte (volume, vitesse, exactitude, coût), au moins deux options avec avantages et inconvénients, décision appuyée sur CAP/BASE, conséquences et plan B. Deux exemples sont fournis : ADR-001 PostgreSQL pour commandes et stock (exactitude, contre MongoDB et Cassandra), ADR-002 MongoDB pour le catalogue (schéma souple, lien par product_id vérifié par le code).

### 1.9 Livrables

| Livrable | Contenu | Format |
|---|---|---|
| Dossier technique | Contexte, architecture argumentée, ADR par volet, choix technologiques, difficultés et arbitrages | 15 à 25 pages |
| Dépôt de code | Les quatre volets, docker-compose, scripts, README d'installation | Espace dédié |
| Documentation technique | Schémas de données, OpenAPI et GraphQL, schéma d'architecture, guide d'utilisation | Versionnée avec le code |
| Soutenance | Démo live (dont le temps réel) et défense des choix | 20 à 30 min |

Technologies suggérées : PostgreSQL, MongoDB, Docker, MinIO, Delta Lake ou Iceberg, Spark, FastAPI, GraphQL, OpenAPI, Prometheus, Grafana, OpenTelemetry, Kafka, Spark Structured Streaming.

### 1.10 Les données disponibles

Le dossier `dataset/` contient un extrait d'avril 2020 d'un jeu public de comportement e-commerce (colonnes `event_time, event_type, product_id, category_id, category_code, brand, price, user_id, user_session`, avec des événements de type view, cart, purchase). Deux versions : un CSV filtré « électronique et informatique » d'environ 1,4 Go (zippé à 258 Mo) et un petit extrait Logitech de 667 lignes, obtenu par le script `filtrer_csv.sh` (un simple grep). Ce jeu est idéal pour alimenter le producteur Kafka (rejeu des clics) et le batch du Data Lake, et pour amorcer le catalogue MongoDB (produits, catégories, prix). Attention : les prix y sont en euros décimaux alors que la plateforme stocke des centimes, et il n'y a ni entrepôts ni paiements : ceux-ci doivent être générés.

---

## Partie 2. Analyse de l'énoncé

### 2.1 Les ambitions

**Une plateforme complète, de bout en bout.** Le projet n'est pas une base de données ni un pipeline isolé : c'est l'assemblage de quatre modules (SQL/NoSQL, Lakehouse, microservices/API, streaming) dans un système unique qui démarre avec une commande. C'est l'ambition la plus structurante : chaque brique est notée, mais c'est leur cohérence qui fait la différence à l'oral.

**Des données réelles à l'écran.** L'énoncé le répète deux fois : le jury vérifie que la maquette affiche des données venant des bases, des API et de Kafka. Une maquette statique ou des chiffres codés en dur seraient immédiatement sanctionnés.

**L'argumentation autant que le code.** La grille d'évaluation est formulée avec les verbes « justifie », « explique », « argumente », « démontre sa compréhension ». Les ADR, la matrice des rôles, le tableau streaming par rôle et les indicateurs chiffrés sont là pour nourrir cet argumentaire. Le jury construira une contradiction : il faut savoir dire pourquoi PostgreSQL et pas MongoDB pour les commandes, pourquoi pas de streaming pour le catalogue, pourquoi Delta plutôt qu'Iceberg.

**Des démonstrations de panne.** Quatre « pannes volontaires » sont attendues : le circuit breaker qui s'ouvre (Stock arrêté), la reprise Spark après crash (checkpoint), le service qui passe en dégradé dans Grafana, le time-travel Delta. Ce sont les moments forts d'une soutenance.

### 2.2 Ce que la grille regarde vraiment

La grille de soutenance note 8 compétences de 0 à 5 (non démontré 0, débutant 2, intermédiaire 3, professionnel 5), ramenées sur 20. La grille Moodle détaille 28 critères. En les croisant avec l'énoncé, voici ce qui fait gagner des points pour chaque compétence :

| Compétence | Ce que le jury attend | Preuves à préparer |
|---|---|---|
| C1.1 Relationnel | Structure justifiée, normalisation, intégrité, performance, **tests de charge** | MCD/MLD, scripts SQL, contraintes, EXPLAIN avant/après, partitionnement, backup/restore, un test de charge (k6 ou Locust) |
| C1.2 NoSQL | Pertinence du choix au regard des données et des usages analytiques ou IA | ADR-002, exemples de documents hétérogènes, index texte, requêtes GraphQL |
| C1.3 Data Lake | Intégration multi-sources, **indicateurs de performance (latence, capacité, vitesse)**, sécurité et protection des données | Schéma des 4 zones, MinIO, Delta, catalogue, pseudonymisation de l'email, rapport qualité, métriques du pipeline |
| C1.4 Scalabilité et résilience | Haute disponibilité, résilience testée, scalabilité argumentée | Circuit breaker, retry, bulkhead, Kafka partitionné, réplicas possibles, plan de montée en charge (Black Friday) |
| C2.1 API | Utilité, exposition, interopérabilité, **authentification et autorisation, quotas** | OpenAPI + GraphQL contract-first, gateway avec JWT et rate limiting, démo 401/403/200 |
| C2.2 Streaming | Compréhension du système distribué, adéquation au temps réel, **veille technologique**, micro-batch et temps réel | Kafka + Spark, fenêtres, watermark, checkpoint, exactly-once, comparaison Spark vs Flink vs Kafka Streams |
| C2.3 Transformation | Processus de transformation et d'intégration fiable à grande échelle, données structurées pour l'analyse multidimensionnelle | Pipeline raw → consumption, modèle en étoile ou agrégats en consumption, qualité |
| C2.4 Optimisation | Leviers d'optimisation justifiés, **indicateurs** d'efficacité et de qualité | Partitions, compaction, cache, mesures de lag, débit, latence p95/p99 avant/après |

Trois critères Moodle sont souvent oubliés et méritent d'être anticipés : les **tests de charge** de la base, la **veille technologique** sur le streaming, et la **conformité avec les équipes métiers** (montrer qu'on part des besoins de chaque rôle, ce que le tableau « streaming par rôle » permet justement de faire).

### 2.3 Points d'attention

1. **Le délai.** Il reste quatre jours, et l'un des deux membres découvre le projet. Il faut prioriser ce qui se voit dans la grille et en démo, et assumer des simplifications justifiées par écrit : l'énoncé l'autorise explicitement (« même de façon simplifiée ... à justifier dans le dossier »).
2. **Ce qui est rendu dimanche.** L'énoncé ne précise pas si dimanche est la date du dossier, du code ou de la soutenance. À clarifier avec Ilyes : si seule la partie écrite et le dépôt sont attendus dimanche, la démo peut encore mûrir ensuite.
3. **Pas de chiffres en dur.** Toute la maquette doit appeler la gateway. C'est un critère éliminatoire implicite.
4. **L'isolation des services.** Un schéma et un rôle PostgreSQL par service, pas de FK ni de jointure entre schémas. C'est facile à casser par commodité, et le jury peut le vérifier en une requête.
5. **Les centimes.** Prix et montants en entiers de centimes partout, conversion depuis le dataset en euros.
6. **Les secrets.** Aucun `.env` ni mot de passe dans Git. À vérifier dans l'historique du dépôt, pas seulement dans la version courante.
7. **Auth « bonus » mais attendu.** Les diapos le disent bonus, l'énoncé et la grille l'exigent. À faire.
8. **Spring Boot.** L'image `service_spring_boot.png` n'est qu'une alternative du cours. Pas d'incohérence avec le choix Python, à condition de rester en Python (FastAPI) partout.
9. **La lourdeur de la pile.** Kafka, Spark, MinIO, PostgreSQL, MongoDB, Prometheus, Grafana, 5 services et une gateway dans un même docker-compose consomment beaucoup de mémoire (prévoir au moins 12 à 16 Go). Une démo qui ne démarre pas le jour J est le risque numéro un.
10. **La note individualisée.** Chacun doit pouvoir répondre sur n'importe quel volet. Pour toi, cela veut dire comprendre l'ensemble avant de coder.

### 2.4 Aspects challenging

- **Exactly-once de bout en bout** avec Spark Structured Streaming : simple avec un puits Delta (écriture idempotente + checkpoint), beaucoup plus délicat vers PostgreSQL ou vers une API. Il faut savoir expliquer la garantie réellement obtenue.
- **La Saga et l'idempotence** : réserver le stock, payer, compenser en cas d'échec, sans double réservation si la requête arrive deux fois (clé d'idempotence stockée).
- **Le circuit breaker** en Python : pas de Resilience4j, il faut une bibliothèque (pybreaker, tenacity pour le retry) ou une implémentation maison, et le rendre visible (état exposé en métrique).
- **Spark + Delta + MinIO** : la configuration S3A et les versions de jars compatibles sont une source classique de journées perdues.
- **GraphQL sécurisé** : contrôle des rôles sur chaque resolver, pas seulement à l'entrée.
- **L'observabilité complète** : métriques, traces OpenTelemetry et alertes Grafana sur 5 services, c'est beaucoup de configuration pour peu de code.
- **Les indicateurs chiffrés** : il faut des mesures (lag, p95, débit) prises sur la vraie démo, et au moins un « avant / après optimisation ».
- **La logistique** : aucune donnée d'entrepôt ni de livraison dans le dataset, il faut un générateur réaliste.

---

## Partie 3. Liste d'actions et tickets

Le dépôt d'Ilyes n'a pas encore été consulté : la colonne « Statut » est à remplir après lecture du repo. Les priorités sont pensées pour dimanche : **P0** = indispensable pour la note et la démo, **P1** = gagne des points nettement, **P2** = si le temps le permet, sinon à justifier comme simplification dans le dossier.

### Épique 0. Reprise et socle

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T0.1 | Lire le dépôt, lancer `docker compose up`, noter ce qui marche et ce qui casse | P0 | à faire |
| T0.2 | Clarifier avec Ilyes : livrable de dimanche (dossier, code, soutenance ?), répartition des volets | P0 | à faire |
| T0.3 | Arborescence mono-repo conforme (`contracts/`, `services/`, `data/`, `gateway/`, `observability/`, `docs/`, `ci/`, `ui/`) | P0 | à vérifier |
| T0.4 | `docker-compose.yml` qui démarre tout en une commande, healthchecks, `.env.example`, `.env` dans `.gitignore` | P0 | à vérifier |
| T0.5 | Vérifier l'absence de secrets dans l'historique Git | P0 | à vérifier |
| T0.6 | README : prérequis (RAM), lancement, comptes de test, scénario de démo | P0 | à vérifier |

### Épique 1. Stockage SQL et NoSQL (C1.1, C1.2)

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T1.1 | Scripts SQL ou migrations Alembic : schémas orders, inventory, payments, auth ; un rôle PostgreSQL par service avec GRANT limités | P0 | à vérifier |
| T1.2 | Contraintes d'intégrité : PK, FK intra-schéma, CHECK quantités et montants ≥ 0, montants en centimes | P0 | à vérifier |
| T1.3 | Collection MongoDB `catalog` : validation de schéma souple, `product_id` unique, index texte (name, description), index category, champ status | P0 | à vérifier |
| T1.4 | Script de seed : produits depuis le dataset (conversion en centimes, attributs par catégorie), entrepôts, stock, clients, utilisateurs internes | P0 | à vérifier |
| T1.5 | Index et EXPLAIN ANALYZE avant/après sur 1 ou 2 requêtes (commandes par client, par date) | P1 | à faire |
| T1.6 | Partitionnement de `orders` par mois (déclaratif PostgreSQL) | P1 | à faire |
| T1.7 | Script de sauvegarde (`pg_dump`, `mongodump`) et test de restauration documenté | P1 | à faire |
| T1.8 | Test de charge (Locust ou k6) sur `POST /v1/orders`, résultats dans le dossier | P2 | à faire |
| T1.9 | ADR-001 PostgreSQL et ADR-002 MongoDB | P0 | à faire |

### Épique 2. Microservices et API (C2.1, C1.4)

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T2.1 | Contrats écrits d'abord : `contracts/*.openapi.yaml` (orders, inventory, payments, auth, dashboard), `catalog.graphql`, schémas d'événements Kafka | P0 | à vérifier |
| T2.2 | inventory-api (FastAPI) : GET stock, warehouses ; POST stock, reserve, release (idempotent) | P0 | à vérifier |
| T2.3 | payments-api : POST /payments idempotent, refus au-dessus de 200 € | P0 | à vérifier |
| T2.4 | catalog-api : GraphQL (Strawberry ou Ariadne) CRUD + archive, création du stock à la création d'un produit | P0 | à vérifier |
| T2.5 | orders-api : création transactionnelle, appels catalogue / stock / paiement, Saga de compensation, clé d'idempotence | P0 | à vérifier |
| T2.6 | Résilience dans orders-api : timeout, retry (tenacity), circuit breaker (pybreaker), bulkhead (pool de connexions limité) ; état du breaker exposé | P0 | à faire |
| T2.7 | auth-api : login, bcrypt, JWT 15 min + refresh, tables users / roles / user_roles, seed des 5 rôles | P0 | à vérifier |
| T2.8 | Décorateur `require_role` partagé, matrice des droits appliquée, log des 401/403, contrôle par resolver GraphQL | P0 | à faire |
| T2.9 | Gateway NGINX (ou Traefik/Kong) : routage `/api/v1/...`, vérification JWT, rate limiting | P0 | à vérifier |
| T2.10 | Compte technique `service_account` pour les appels inter-services | P1 | à faire |
| T2.11 | Endpoint `GET /v1/dashboard/summary` qui agrège les KPI du jour pour l'onglet 1 | P0 | à faire |

### Épique 3. Temps réel (C2.2, C2.4)

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T3.1 | Kafka (mode KRaft) + topics `clickstream-events`, `orders-events`, `inventory-events` partitionnés (par warehouse_id pour la logistique) | P0 | à vérifier |
| T3.2 | Producteur Python qui rejoue le CSV d'avril 2020 en temps accéléré, et un générateur d'événements stock et livraison | P0 | à vérifier |
| T3.3 | Job Spark Structured Streaming : fenêtres de 30 s à 1 min, watermark, état, KPI du jour | P0 | à vérifier |
| T3.4 | Un cas d'usage d'alerte de bout en bout (rupture de stock proche ou paiement en échec), visible dans le dashboard | P0 | à faire |
| T3.5 | Checkpoint sur MinIO + démo d'arrêt et reprise sans perte ni doublon ; écrire la garantie obtenue (exactly-once vers Delta) | P0 | à faire |
| T3.6 | Panier abandonné en fenêtre de session de 30 min | P2 | à faire |
| T3.7 | Mesures : messages/s, lag consommateur, latence événement → écran ; un avant/après (plus de partitions) | P1 | à faire |

### Épique 4. Data Lake et Lakehouse (C1.3, C2.3)

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T4.1 | MinIO avec buckets ou préfixes raw / staging / curated / consumption | P0 | à vérifier |
| T4.2 | Ingestion batch du CSV vers raw, et streaming Kafka vers raw | P0 | à vérifier |
| T4.3 | Spark raw → staging (typage, dédoublonnage, pseudonymisation de l'email par hachage salé) → curated (Delta) → consumption (agrégats par jour, catégorie, entrepôt) | P0 | à faire |
| T4.4 | Contrôles qualité (nulls, doublons, valeurs aberrantes), quarantaine des lignes rejetées, rapport qualité | P1 | à faire |
| T4.5 | Taux de remplissage par entrepôt et alerte au-dessus de 90 %, exposé pour l'onglet Logistique | P0 | à faire |
| T4.6 | Démo time-travel Delta (`VERSION AS OF`) | P1 | à faire |
| T4.7 | Catalogue de données (fichier YAML ou Markdown : source, propriétaire, fraîcheur, schéma) | P1 | à faire |
| T4.8 | Compaction des petits fichiers Delta (OPTIMIZE) et mesure de la taille moyenne | P2 | à faire |

### Épique 5. Observabilité (C1.4, C2.4)

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T5.1 | `/metrics` Prometheus sur chaque service (prometheus-fastapi-instrumentator) | P0 | à faire |
| T5.2 | Prometheus + Grafana provisionnés (datasource et dashboard en fichiers) : latence p95, taux d'erreur, débit, lag Kafka | P0 | à faire |
| T5.3 | Règle d'alerte « service dégradé » + démo d'arrêt d'un service | P1 | à faire |
| T5.4 | Traces OpenTelemetry (collector + Jaeger ou Tempo) sur le parcours commande | P2 | à faire |
| T5.5 | Logs JSON lisibles avec identifiant de corrélation | P2 | à faire |

### Épique 6. Interface (5 onglets)

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T6.1 | Brancher la maquette sur la gateway : remplacer toutes les données simulées par des appels API | P0 | à faire (la maquette fournie est 100 % simulée) |
| T6.2 | Écran de login et propagation du JWT ; onglets filtrés par rôle | P0 | à faire |
| T6.3 | Formulaire de création et modification de produit (GraphQL) | P0 | à faire |
| T6.4 | Rafraîchissement automatique de la vue d'ensemble et des alertes (polling ou SSE) | P1 | à faire |

### Épique 7. Qualité, CI et sécurité

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T7.1 | Tests pytest : unitaires (Saga, idempotence, droits), API, un parcours complet | P1 | à vérifier |
| T7.2 | Workflow GitHub Actions : lint + tests à chaque push | P1 | à vérifier |

### Épique 8. Dossier et soutenance

| # | Ticket | Prio | Statut |
|---|---|---|---|
| T8.1 | ADR par volet (au moins 4) : PostgreSQL, MongoDB, Delta vs Iceberg et MinIO, Spark Streaming vs Flink, gateway, choix de ne pas streamer le catalogue | P0 | à faire |
| T8.2 | Dossier technique 15 à 25 pages : contexte, architecture, ADR, choix, difficultés, arbitrages, indicateurs mesurés, simplifications assumées | P0 | à faire |
| T8.3 | Schémas : architecture, MLD PostgreSQL, documents MongoDB, zones du lake, flux Kafka | P0 | à faire |
| T8.4 | Section veille technologique streaming (Kafka Streams, Flink, Spark, Redpanda) et matrice rôles × besoin temps réel | P1 | à faire |
| T8.5 | Support de soutenance (10 min) et script de démo minuté avec les 4 pannes volontaires | P0 | à faire |
| T8.6 | Répétition de la démo de bout en bout sur une machine propre, plan B en vidéo si la pile ne démarre pas | P0 | à faire |
| T8.7 | Préparer les réponses aux questions probables du jury (CAP, exactly-once, Saga, pourquoi pas Cassandra, montée en charge Black Friday) | P1 | à faire |

### Proposition de planning jusqu'à dimanche

- **Jeudi 10** : T0.1 à T0.6 (état des lieux avec Ilyes), répartition des épiques. Commencer les ADR (T1.9, T8.1), qui ne dépendent pas du code.
- **Vendredi 11** : compléter les P0 manquants côté services, auth et gateway (épique 2) et côté streaming (T3.3 à T3.5).
- **Samedi 12** : Data Lake P0 (T4.3, T4.5), observabilité P0, branchement de la maquette (T6.1 à T6.3). Mesures et captures pour le dossier.
- **Dimanche 13** : rédaction finale du dossier (T8.2, T8.3), README, répétition de la démo (T8.5, T8.6), puis P1 restants si le temps le permet. Tout P2 non fait devient un paragraphe « simplification assumée » dans le dossier.
