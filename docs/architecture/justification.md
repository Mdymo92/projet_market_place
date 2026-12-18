# Justification des choix d'architecture

Ce document explique pourquoi chaque brique de la plateforme Market a été choisie, quelles alternatives ont été écartées et quels compromis cela implique. Le schéma correspondant est dans `architecture.png`. Les décisions les plus structurantes sont détaillées dans les ADR (`docs/adr/`).

## Principes directeurs

1. **Chaque service possède ses données.** Aucun service ne lit les tables d'un autre ; il passe par son API ou par un événement Kafka.
2. **Le contrat avant le code.** Les API REST (OpenAPI), le schéma GraphQL et le format des événements sont écrits et relus avant toute implémentation.
3. **Cohérence forte là où il y a de l'argent et du stock, cohérence finale ailleurs.**
4. **Tout est observable et tout se lance en une commande.**
5. **Une seule famille de langages côté serveur (Python)** pour les services et les traitements Spark, afin de limiter ce que deux personnes doivent maîtriser en huit semaines.

## 1. Accès

### Application web : React + Vite

- **Rôle :** la boutique (visiteurs et clients), les cinq onglets de la maquette (Vue d'ensemble, Commandes, Catalogue, Logistique, Observabilité), un sixième onglet Accès & rôles pour l'admin, et l'écran de connexion.
- **Pourquoi :** écosystème le plus répandu pour reproduire fidèlement une maquette, démarrage instantané avec Vite, composants de graphiques disponibles. L'interface s'adapte au rôle de l'utilisateur et n'affiche aucun chiffre écrit en dur : tout vient des API.
- **Écarté :** Angular, plus structurant mais trop lourd pour six onglets ; une page HTML statique, qui ne permettrait pas la gestion des rôles et du token.

### Grafana

- **Rôle :** tableaux de bord techniques et métier, un par rôle décrit dans le sujet.
- **Pourquoi :** il lit à la fois Prometheus (métriques), Loki (logs) et Jaeger (traces). Un seul outil suffit donc pour comprendre un incident.

## 2. Passerelle : Kong

- **Rôle :** point d'entrée unique (port 8000) devant tous les services.
- **Pourquoi :**
  - vérification du JWT par un plugin natif : une requête sans token ou avec un token expiré est refusée (401) avant d'atteindre un service ;
  - limitation du nombre d'appels (rate limiting), plus stricte sur la route de connexion pour freiner les tentatives de mot de passe ;
  - configuration déclarative (mode sans base de données) versionnée dans Git, donc reproductible et relisible en revue de code.
- **Écarté :** Traefik, très bon routeur mais sans vérification JWT complète en natif ; NGINX, où tout serait à écrire à la main.
- **Compromis :** Kong vérifie *qui* appelle, pas *ce qu'il a le droit de faire*. Ce second contrôle est fait dans chaque service (voir RBAC).

## 3. Services

### FastAPI (Python)

- **Rôle :** les six services : Auth, Orders, Stock, Payment, Catalog, Dashboard API. Le Dashboard API ne lit aucune base de service : il lit le lake, l'API du service Stock et Prometheus.
- **Pourquoi :** même langage que les traitements Spark ; génération OpenAPI et validation des entrées (Pydantic) intégrées ; fonctionnement asynchrone, utile pour les timeouts et pour limiter les appels simultanés (bulkhead).
- **Écarté :** Spring Boot, robuste mais qui ajouterait un deuxième langage à maîtriser.

### Structure de chaque service (ADR-007)

- **Pourquoi :** chaque service est un dossier autonome (`app/`, `tests/`, `Dockerfile`, `requirements.txt`) découpé en couches : `routers` (HTTP), `schemas` (Pydantic), `services` (règles métier), `repositories` (requêtes), `models` (tables), `clients` (appels aux autres services). Un service peut être construit, testé et déployé seul, comme le montre le modèle donné par l'enseignant.
- **Code commun :** le petit kit (JWT, RBAC, erreurs, logs, traces, client résilient) est copié dans chaque service plutôt que partagé par une bibliothèque. Un test vérifie que les copies sont identiques.
- **Écarté :** une bibliothèque commune installée dans tous les services, plus courte mais qui recrée un couplage : la modifier oblige à reconstruire tous les services.

### SQLAlchemy et Alembic

- **Pourquoi :** chaque service SQL décrit ses tables (SQLAlchemy 2.0) et fait évoluer son propre schéma par des migrations versionnées (Alembic), lancées au démarrage du conteneur. Les scripts d'initialisation de PostgreSQL ne créent plus que les rôles et les schémas.
- **Écarté :** des scripts SQL lancés une seule fois au premier démarrage de PostgreSQL : impossible de faire évoluer une table sans tout recréer.
- **Compromis :** les partitions et contraintes avancées restent écrites en SQL dans les migrations.

### Authentification : JWT de 15 minutes et refresh token

- **Pourquoi :** le JWT est sans état : Kong et chaque service le vérifient avec la même clé, sans appeler le service Auth à chaque requête. Il contient l'identifiant de l'utilisateur (`sub`), ses rôles et sa date d'expiration, jamais son email : un JWT est signé mais lisible. La durée courte limite l'impact d'un vol ; le refresh token est à usage unique et stocké haché en base. Les mots de passe sont hachés avec bcrypt.
- **Comptes de service :** le service Orders obtient son propre token (rôle `service_account`) pour appeler Stock et Payment.
- **Écarté :** des sessions côté serveur, qu'il faudrait partager entre tous les services.

### Contrôle des rôles (RBAC) dans chaque service

- **Pourquoi :** six rôles (admin, catalog_manager, analyst, logistics, service_account, customer) et une matrice unique (`app/security/rbac.py`, copiée à l'identique dans chaque service, et `docs/rbac.md`). Un rôle non autorisé reçoit un 403, et le refus est enregistré (qui, quoi, quand).
- **Clients (précision de l'enseignant) :** un client consulte le catalogue sans compte. Il s'inscrit ou se connecte seulement pour commander, avec le même mécanisme que le personnel (JWT, 401 à la gateway, 403 dans le service). Sur la seule route du catalogue, Kong laisse passer une requête sans token comme « anonyme » ; le service catalogue ne lui permet que la lecture des produits actifs, et répond 401 si un token est envoyé mais invalide. Le service Commandes retrouve le client à partir du token, jamais de la requête : un client ne voit et ne crée que ses propres commandes (403 sinon).
- **Écarté :** tout contrôler dans Kong, ce qui est impossible au niveau d'un champ GraphQL ou d'une règle métier ; un rôle `customer` capable de lire toutes les commandes et filtré côté interface, car le filtre doit être appliqué par le service.

### Catalogue en GraphQL, schéma d'abord (Ariadne)

- **Pourquoi :** le sujet impose l'approche « contrat d'abord » ; avec Ariadne, le fichier `schema.graphql` est le contrat et le code s'y conforme. GraphQL convient au catalogue car les attributs varient selon la catégorie : l'interface demande seulement les champs qu'elle affiche.
- **CRUD complet :** créer, lire, modifier, archiver, supprimer. Le `product_id` est attribué par le service (compteur MongoDB). À la création, Catalog crée les lignes de stock via l'API du service Stock. Un produit déjà commandé n'est jamais supprimé mais archivé (`status: inactive`), ce que Catalog vérifie auprès du service Commandes.
- **Écarté :** Strawberry, où le schéma est déduit du code (l'inverse de ce qui est demandé).
- **Appels sortants du catalogue :** le tableau du sujet dit que le catalogue n'appelle personne, mais la consigne de l'onglet 3 (« créer le stock, archiver un produit commandé ») oblige Catalog à appeler Stock à la création et Orders avant une suppression. Ce sont deux appels ponctuels, liés à une écriture du personnel, faits par le client résilient avec le token de l'appelant. Ils ne créent pas de chaîne d'appels sur le chemin d'une commande : Orders reste le seul orchestrateur.
- **Problème N+1 et profondeur des requêtes :** en GraphQL, c'est le client qui choisit la forme de la requête. Un résolveur naïf qui appelle un autre service pour chaque élément d'une liste ferait 1 + N appels. Notre schéma est plat (`products > items > champs`, profondeur 3) et le seul champ qui viendrait d'ailleurs, `stock`, sera chargé en un seul appel par page (tous les `product_id` de la page en une requête au service Stock, le principe du DataLoader). Une règle de validation refuse en plus toute requête de profondeur supérieure à 5, avant l'exécution du moindre résolveur (`app/routers/depth_limit.py`, erreur `BAD_USER_INPUT`).

### Saga orchestrée par le service Orders

- **Pourquoi :** une commande touche trois services qui ont chacun leur base. Orders appelle aussi Catalog pour vérifier que le `product_id` existe et relire le prix au moment de la commande. Une transaction unique est impossible ; la Saga enchaîne les étapes (réserver le stock, payer, confirmer) et compense en cas d'échec (paiement refusé au-delà de 200 €, stock libéré). Chaque étape est tracée dans `orders.saga_log`.
- **Orchestration plutôt que chorégraphie :** le déroulé est lisible à un seul endroit, plus simple à tester et à expliquer.
- **Écarté :** la transaction distribuée en deux phases (2PC), lente et fragile si un participant tombe.

### Idempotence

- **Pourquoi :** un retry réseau ne doit pas créer deux commandes ni réserver deux fois le stock. Chaque POST qui modifie l'état exige un en-tête `Idempotency-Key`, stocké avec une contrainte d'unicité.

### Résilience des appels entre services

- **Timeout** (2 s) : un appel ne reste jamais bloqué.
- **Retry** (3 tentatives, attente croissante) : uniquement sur erreur réseau ou 502/503/504.
- **Circuit breaker** : après 5 échecs consécutifs, les appels échouent immédiatement pendant 30 s ; l'API répond 503 au lieu de faire attendre l'utilisateur.
- **Bulkhead** : nombre maximal d'appels simultanés vers une dépendance, pour qu'un service lent n'épuise pas les ressources de l'appelant.
- **Outils :** httpx, tenacity, pybreaker, regroupés dans `ResilientClient`.

### Communication entre services

- **Synchrone (REST) quand l'appelant a besoin de la réponse pour continuer :** Orders doit savoir si le stock est réservé et si le paiement est accepté avant de répondre au client.
- **Asynchrone (Kafka, publication/abonnement) quand plusieurs consommateurs réagissent au même fait :** un événement de commande est lu par la copie vers le lake et par la détection d'alertes, sans que le producteur les connaisse. Ajouter un consommateur ne demande aucune modification du producteur.
- **Pas de gRPC :** gRPC se justifie pour des échanges internes à très fort débit avec un contrat binaire strict. Nos appels synchrones sont peu nombreux (quelques appels par commande), et le gros volume (clics, événements) passe déjà par Kafka. REST reste lisible dans les logs, testable avec curl et consommable par le navigateur à travers Kong.
- **Pas de HATEOAS :** nos seuls clients sont notre propre interface et nos services, livrés ensemble avec les mêmes contrats. Les transitions d'état d'une commande sont décidées par le serveur (la Saga), pas par des boutons du client. Des liens `_links` seraient utiles pour des partenaires externes dont on ne maîtrise pas le code ; c'est une évolution possible.
- **Versionnement :** une seule stratégie, la version dans l'URL (`/v1`). Aucun changement cassant n'a encore eu lieu, donc pas d'en-têtes `Deprecation` ni `Sunset` pour l'instant ; un changement cassant passerait par `/v2` publié en parallèle.

### Découverte des services et contrôles de santé

- **Découverte côté serveur, par le DNS de Docker :** chaque conteneur est joignable par son nom (`http://stock-service:8000`) sur le réseau `market`. Kong et les services n'utilisent jamais d'adresse IP. C'est le même principe que le nom DNS d'un Service Kubernetes, sans le cluster.
- **Adresse qui change :** un conteneur recréé reçoit une nouvelle IP. Kong garde par défaut une réponse DNS 600 s ; nous la limitons à 5 s (`KONG_DNS_VALID_TTL`) et interdisons une adresse périmée (`KONG_DNS_STALE_TTL: 0`), ce qui évite les 502 après un redémarrage.
- **Contrôles de santé :** chaque image de service déclare un `HEALTHCHECK` sur `/health` (Dockerfile), et PostgreSQL, MongoDB et Kafka ont le leur dans `docker-compose.yml`. Les services ne démarrent qu'une fois leurs bases saines (`depends_on: condition: service_healthy`), et Docker redémarre un conteneur arrêté (`restart: unless-stopped`). Prometheus surveille `up` et le taux d'erreur de chaque service et lève une alerte quand l'un d'eux tombe ou se dégrade.
- **Écarté :** Kubernetes (registre, sondes liveness et readiness, répartition entre plusieurs Pods) ; voir la partie Déploiement. Un registre comme Consul ou Eureka n'apporterait rien avec une seule instance par service.
- **Limite :** `/health` répond que le processus est vivant (liveness), pas qu'il est prêt (readiness : base joignable). Avec une seule instance par service, il n'y a pas d'autre instance vers laquelle basculer ; une sonde readiness serait utile dès qu'on en lance plusieurs.

## 4. Données

### PostgreSQL : commandes, stock, paiements, utilisateurs

- **Pourquoi :**
  - transactions ACID : une commande et ses lignes sont enregistrées ensemble ou pas du tout ;
  - clés étrangères et contraintes CHECK (le stock ne peut jamais devenir négatif) ;
  - verrou de ligne (`SELECT ... FOR UPDATE`) : le dernier article n'est vendu qu'une fois ;
  - partitionnement natif de la table des commandes par mois, pour garder des requêtes rapides quand le volume grossit.
- **Théorème CAP :** pour l'argent et le stock, on privilégie la cohérence. Afficher un stock faux reviendrait à vendre ce qu'on n'a pas.
- **Isolation :** un schéma et un rôle par service. Le rôle `orders_svc` ne peut pas lire `inventory` (vérifié par la CI). Le tableau de bord lit le stock restant par l'API du service Stock, pas dans sa base. Seule l'extraction batch vers le lake utilise un compte `analytics_reader` en lecture seule, dans PostgreSQL comme dans MongoDB (ADR-003).
- **Écarté :** MongoDB et Cassandra, en cohérence finale, où l'intégrité serait laissée au code.

### MongoDB : catalogue produits

- **Pourquoi :** chaque catégorie a ses propres attributs (pointure, autonomie, longueur de câble). Un document les porte naturellement ; les champs obligatoires restent validés par `$jsonSchema`, et un index texte sert la recherche. Le catalogue est surtout lu : un prix affiché avec quelques secondes de retard est acceptable (BASE), car le service Orders relit le prix au moment de la commande.
- **Écarté :** une colonne JSONB dans PostgreSQL, possible mais moins pratique pour interroger et valider des attributs libres.
- **Compromis :** pas de clé étrangère entre MongoDB et PostgreSQL ; le lien `product_id` est vérifié par le code.

### Kafka (mode KRaft)

- **Rôle :** transport de tous les événements : navigation, commandes, paiements, mouvements de stock, expéditions, alertes.
- **Pourquoi :**
  - journal durable que l'on peut relire, utile pour rejouer un traitement après un incident ;
  - partitions : le parallélisme augmente avec le volume (Black Friday) ;
  - plusieurs lecteurs indépendants (Spark, tableau de bord) sur les mêmes données ;
  - le mode KRaft supprime Zookeeper, soit un conteneur de moins.
- **Clés de partition :** `warehouse_id` pour le stock et les expéditions, `order_id` pour les commandes, ce qui garantit l'ordre des événements d'un même entrepôt ou d'une même commande.
- **Écarté :** RabbitMQ, où un message lu est consommé et ne peut pas être relu.
- **3 brokers, et le théorème CAP :** le cluster a 3 brokers KRaft (`kafka`, `kafka-2`, `kafka-3`) et chaque topic 3 copies (facteur de réplication 3) avec `min.insync.replicas=2`. Les producteurs écrivent avec `acks=all` (valeur par défaut des clients Kafka 3.x, écrite en dur dans les relais outbox ; le générateur active aussi l'idempotence, qui évite les doublons lors d'un retry) : une écriture n'est confirmée que si deux copies l'ont reçue. La perte d'un broker ne coûte donc rien (un autre leader est élu en quelques secondes, testé par `make kafka-failover`), et la perte de deux bloque les écritures plutôt que de risquer une incohérence : les événements attendent alors dans l'outbox des services, les commandes continuent. C'est le choix de la cohérence (CP) pour des événements de commande et de paiement, qu'on ne veut ni perdre ni compter deux fois. Détail et mesures : `docs/haute-disponibilite.md`, section 5.

### Spark Structured Streaming

- **Rôle :** indicateurs en continu (commandes, chiffre d'affaires, panier moyen, ruptures) et détection d'alertes (stock bas, échecs de paiement, pic de commandes, panier abandonné, entrepôt saturé).
- **Pourquoi :** fenêtres glissantes, watermark pour les événements en retard, état, checkpoint pour reprendre après un arrêt. Combiné à Delta Lake, chaque événement est écrit une seule fois (exactly-once). Le même moteur sert aussi au batch.
- **Écarté :** Apache Flink, plus faible latence mais un second moteur à maîtriser.

### Data Lake : MinIO + Delta Lake

- **MinIO :** stockage objet compatible S3, en local et gratuit ; le même code fonctionnerait sur AWS S3.
- **Delta Lake :** ajoute aux fichiers Parquet des transactions ACID, le time travel (revenir à une version passée d'une table) et le MERGE.
- **Quatre zones :**
  - **raw :** données telles que reçues, jamais modifiées, ce qui permet de tout rejouer ;
  - **staging :** typage, dédoublonnage sur `event_id`, contrôles qualité, lignes rejetées mises en quarantaine, email client haché ;
  - **curated :** tables métier jointes (commandes avec lignes et produits, historique de stock) ;
  - **consumption :** agrégats prêts pour le tableau de bord.
- **Catalogue de données :** une fiche par table Delta (`data/lake/catalogue/`) décrit sa source, le job qui l'écrit, ses colonnes et sa partition. `ci/tests/test_data_catalog.py` échoue si un job écrit une table sans fiche.
- **Écarté :** Parquet seul (pas de transactions, risque de fichiers partiels) ; Apache Iceberg, équivalent fonctionnel mais moins intégré à Spark dans notre configuration.

### Spark batch

- **Rôle :** extraction périodique de PostgreSQL (JDBC) et du catalogue MongoDB (connecteur Spark MongoDB) vers la zone raw, avec des comptes en lecture seule, puis promotion de zone en zone.
- **Pourquoi :** même moteur et même code que le streaming.
- **Lecture directe des tables (ADR-003) :** c'est une exception assumée au principe « un service ne lit jamais les tables d'un autre ». Le rôle `analytics_reader` n'a que `SELECT` sur `orders`, `inventory` et `payments`, jamais sur `auth`, et n'est utilisé que par deux traitements de la plateforme data : l'extraction batch vers raw et la photo de départ du stock par entrepôt dans `spark-alerts`. Aucun service applicatif ne l'utilise. Côté MongoDB, un utilisateur du même nom n'a que le rôle `read` sur la base du catalogue. Passer par les API ferait transiter des millions de lignes en JSON pour une copie de nuit. Le risque, c'est qu'un changement de table casse l'extraction : les contrôles de la zone staging le détectent (lignes en quarantaine, job en échec), sans jamais corrompre le lake.
- **Cible :** une capture de changements (CDC, par exemple Debezium) lirait le journal de PostgreSQL et publierait chaque modification dans Kafka. Le lake n'aurait plus qu'un seul chemin d'entrée (Kafka vers raw), sans dépendre du format des tables. Non retenue pour le prototype : un composant de plus à faire tourner et à expliquer, pour un gain qui ne se voit pas sur les volumes de la démonstration.

### Lambda plutôt que Kappa

- **Ce que nous avons :** une architecture Lambda. La couche batch (`make lake`) recalcule l'historique complet de zone en zone ; la couche rapide (`spark-alerts`) calcule les indicateurs de la minute et les alertes ; la couche de service (Dashboard API) combine les deux : chiffres du jour depuis `consumption`, minute en cours depuis `realtime_kpis`, alertes en direct.
- **Pourquoi pas Kappa :** Kappa ferait tout passer par le flux et recalculerait en rejouant Kafka. Or une partie de nos sources n'est pas dans Kafka : l'état des tables PostgreSQL (commandes, stock, capacités des entrepôts) arrive par extraction batch, et le sujet demande explicitement une ingestion batch. Rejouer tout l'historique supposerait aussi une rétention Kafka illimitée, alors que le lake est déjà ce journal durable et moins cher.
- **Le coût de Lambda, et comment on le limite :** deux chemins peuvent donner deux chiffres différents. Les règles métier ne sont écrites qu'une fois par chemin et testées (`data/spark/tests`), le batch reste la référence pour les chiffres du jour, et le test de bout en bout vérifie que les totaux du lake égalent ceux de PostgreSQL.

### Pourquoi pas un data mesh

- Le data mesh répond à un problème d'organisation : plusieurs équipes de domaine, chacune propriétaire de ses données. Nous sommes deux, avec un seul lake et une seule équipe data : découper le lake par domaine ajouterait de la gouvernance sans personne pour la porter.
- Nous en gardons les idées utiles : chaque service est propriétaire de ses données opérationnelles (un schéma et un rôle par service), les événements suivent des contrats versionnés (`contracts/events/`, notre équivalent des data contracts), et la Dashboard API expose les données du lake comme un produit, documenté par son contrat OpenAPI. Le lake est rangé par domaine source (`raw/events/<topic>`, `raw/postgres/<schéma>`), ce qui permettrait de le découper plus tard.

## 5. Où le temps réel est vraiment utile

Le streaming coûte plus cher qu'un traitement par lot (plus de ressources, de réglages et de surveillance). On ne l'utilise que là où l'attente se paie, en suivant le tableau du sujet.

| Rôle | Besoin | Choix | Indicateurs suivis |
| --- | --- | --- | --- |
| service_account (paiement) | Détecter un taux anormal d'échecs de paiement | Streaming, taux d'échec par minute calculé sur la fenêtre encore ouverte, exactly-once vers Delta | Latence mesurée (`latency_ms` de chaque alerte), aucun doublon ni perte, reprise depuis le checkpoint |
| logistics | Voir une rupture proche ou un entrepôt au-dessus de 90 % | Streaming, contrôle à chaque mouvement de stock (état par produit et par entrepôt), Kafka partitionné par `warehouse_id` | Latence événement vers alerte (mesurée), débit en messages par seconde |
| admin | Savoir en quelques secondes qu'un service ou Kafka se dégrade | Métriques collectées toutes les 5 s, alerte sur le lag | Retard de lecture < 60 s de trafic (le sujet propose 1 000 messages ; en secondes, le seuil garde son sens quel que soit le débit, voir `docs/performance.md` section 9), délai panne vers alerte < 10 s |
| analyst | Ventes du jour, panier abandonné, pic de commandes | Micro-batch toutes les 10 s, fenêtres d'une minute, agrégats pré-calculés, fenêtre de session de 2 min pour les paniers (voir plus bas) | Fraîcheur < 60 s, API p95 < 500 ms |
| catalog_manager | Voir un changement de prix pris en compte | Pas de streaming : une API classique suffit, un événement `product_updated` met à jour le lake | Prise en compte < 1 min |

Chaque rôle a sa ligne dans le tableau Grafana « Temps réel par rôle » (uid `market-roles`), avec au moins deux de ces indicateurs mesurés en direct (`docs/performance.md`, section 10).

La démonstration temps réel porte sur la logistique (rupture de stock proche) et le paiement, là où le besoin est le plus fort. Pour l'analyste et le catalogue, ne pas faire de streaming est un choix assumé, pas un oubli.

**Écarts assumés avec les valeurs indicatives du sujet et de la maquette :**

- **Paiement, latence p99 < 2 s :** non visée. Spark Structured Streaming travaille en micro-batch : un déclenchement toutes les 10 s, donc une alerte de taux d'échec arrive en une dizaine de secondes au mieux. Un taux « par minute » demande de toute façon d'accumuler plusieurs paiements. Pour descendre sous 2 s, il faudrait le mode continu de Spark ou Flink, au prix d'un second moteur (écarté plus haut). La latence réelle est mesurée, pas supposée : chaque alerte porte son `latency_ms`, que le test de bout en bout affiche.
- **Panier abandonné, session de 2 min au lieu de 30 :** une session se ferme après 30 min sans activité dans le sujet, plus le délai du watermark. Sur scène, l'alerte arriverait 32 min après le dernier clic. Avec 2 min, elle arrive en 4 min environ, ce qui reste démontrable. La valeur est une constante (`SESSION_GAP` dans `streaming_alerts.py`) à remonter à 30 min en production ; seul le délai change, pas la logique.
- **Fenêtres d'une minute au lieu de 30 s (maquette) :** la fenêtre reste ouverte et est mise à jour toutes les 10 s, donc l'écran n'attend pas la fin de la minute. Une minute donne des volumes assez grands pour que le seuil de pic de commandes (`ORDER_SPIKE_PER_MIN`) ne se déclenche pas sur un simple hasard, et l'unité « commandes par minute » se lit directement.

## 6. Observabilité

| Brique | Rôle | Pourquoi | Écarté |
| --- | --- | --- | --- |
| Prometheus | Métriques de chaque service, de Kong, Kafka, Spark, MinIO | Standard du marché, règles d'alerte (service arrêté, taux d'erreur, latence, retard des consommateurs Kafka) | |
| OpenTelemetry + Jaeger | Traces distribuées | Suivre une requête de Kong à Orders, Stock et Payment ; standard ouvert, indépendant de l'outil d'affichage | Zipkin, moins complet |
| Loki | Logs | Logs JSON consultables dans Grafana, léger | Elasticsearch, gourmand en mémoire |

## 7. Déploiement : Docker Compose

- **Pourquoi :** le sujet exige un démarrage en une commande. Des profils (core par défaut, `data`, `batch`, `obs`) permettent de lancer une partie seulement sur un ordinateur limité en mémoire.
- **Écarté :** Kubernetes, adapté à la production mais disproportionné pour une démonstration sur un ordinateur portable. Il apporterait le registre de services, les sondes et la montée en charge en ajoutant des Pods ; avec une instance par service, Docker Compose et son DNS couvrent le besoin (voir « Découverte des services »).

## 8. Limites assumées

- **Un seul nœud** pour PostgreSQL, MongoDB et MinIO : pas de haute disponibilité pour ces bases, acceptable pour une démonstration. Le service commandes, qui porte le Saga, tourne en deux instances derrière Kong, et Kafka en cluster de 3 brokers (3 copies par partition), chacun avec un test de panne (`docs/haute-disponibilite.md`).
- **Paiement simulé** : la règle des 200 € remplace un vrai prestataire.
- **Lecture directe des tables par le rôle analytique** au lieu d'une capture de changements (CDC, par exemple Debezium) : plus simple, au prix d'une dépendance au format des tables (ADR-003).
- **Clé JWT partagée (HS256)** : simple à mettre en place ; une version suivante utiliserait une paire de clés (RS256) pour que seul le service Auth puisse signer.
