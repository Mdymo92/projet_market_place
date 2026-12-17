COMPOSE := docker compose
ALL := --profile data --profile obs --profile ui

.PHONY: help env up up-all up-core down clean ps logs seed catalog lake-extract lake-extract-catalog lake-staging lake-curated lake-consumption lake black-friday load failover kafka-failover test smoke lint fmt ui ui-test backup restore go-dashboard-as-analyst go-dashboard-as-customer

help: ## Liste les commandes
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

up: env ## Démarre tout (core + data + obs)
	$(COMPOSE) $(ALL) up -d --build
	@echo "App http://localhost:5173 | Gateway http://localhost:8000 | Kafka UI :8080 | MinIO :9001 | Grafana :3000 | Jaeger :16686"

down: ## Arrête tous les conteneurs (garde les données)
	$(COMPOSE) $(ALL) down

seed: ## Crée un utilisateur de test par rôle
	$(COMPOSE) exec auth-service python -m app.seed_users

up-all: up ## Premier lancement : démarre tout, attend le service auth, puis crée les utilisateurs de test
	$(COMPOSE) up -d --wait auth-service
	$(MAKE) seed

catalog: ## Reconstruit le catalogue de souris gamer et les données de seed depuis data/sources
	python scripts/import_mice.py

lake-extract: ## Batch Spark : copie les tables métier PostgreSQL dans la zone raw du lake
	$(COMPOSE) --profile data --profile batch run --rm spark-batch

lake-extract-catalog: ## Batch Spark : copie le catalogue produits MongoDB dans la zone raw du lake (utilisateur analytics_reader)
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw

lake-staging: ## Batch Spark : raw -> staging (typé, dédoublonné, email hashé), lignes invalides -> quarantine
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging $(args)

lake-curated: ## Batch Spark : staging -> curated (commandes, lignes, stock par jour, sessions, expéditions)
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh staging_to_curated

lake-consumption: ## Batch Spark : curated -> consumption (tables de KPI lues par la Dashboard API)
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh curated_to_consumption

lake: lake-extract lake-extract-catalog lake-staging lake-curated lake-consumption ## Toute la chaîne batch du lake, dans l'ordre

black-friday: ## Démo : 90 s de trafic black friday (x10), le job de streaming lève des alertes order_spike
	$(COMPOSE) --profile data run -d --rm --no-deps --name market-black-friday -e MODE=black_friday generator
	sleep 90; docker stop market-black-friday

load: ## Test de charge du Saga de commande (k6, 60 s), puis les contrôles d'intégrité dans PostgreSQL (voir docs/performance.md)
	bash ci/load/run.sh

failover: ## Haute disponibilité : commandes via Kong pendant qu'une instance orders est arrêtée, puis tuée (docs/haute-disponibilite.md)
	bash ci/load/failover.sh

kafka-failover: ## Haute disponibilité : un broker Kafka sur 3 arrêté, les commandes restent payées et publiées (BROKER=kafka-2 pour en choisir un autre)
	bash ci/load/kafka-failover.sh

test: ## Tous les tests : chaque service, puis les contrôles transverses (sans Docker)
	bash scripts/test_all.sh

smoke: ## Démarre toute la plateforme et lance les contrôles de bout en bout (ci/smoke-test.sh)
	bash ci/smoke-test.sh

ui: ## Lance l'application web en mode dev sur :5173 (Node 22 et la stack démarrée nécessaires)
	cd ui && npm install && npm run dev

ui-test: ## Application web : lint, vérification des types, tests unitaires, build
	cd ui && npm ci && npm run lint && npm run typecheck && npm test && npm run build

backup: ## Sauvegarde PostgreSQL et MongoDB dans ./backups
	./scripts/backup.sh

restore: ## Restaure les dernières sauvegardes de ./backups
	./scripts/restore.sh

go-dashboard-as-analyst: ## Démo auth : token analyst -> GET /v1/dashboard/summary -> 200
	@bash scripts/dashboard_as.sh analyst@market.local SEED_ANALYST_PASSWORD

go-dashboard-as-customer: ## Démo auth : token customer -> GET /v1/dashboard/summary -> 403
	@bash scripts/dashboard_as.sh client36@example.com SEED_CUSTOMER_PASSWORD

# ---------------------------------------------------------------------------
# Commandes de confort : raccourcis pour une commande docker compose ou ruff.
# Pas nécessaires pour lancer le projet ; les commandes ci-dessus font le vrai travail.
# ---------------------------------------------------------------------------

env: ## Crée .env depuis l'exemple (premier lancement seulement)
	@test -f .env || (cp .env.example .env && echo ".env created: change the passwords")

up-core: env ## Démarre seulement les bases, Kafka, la passerelle et les services
	$(COMPOSE) up -d --build

clean: ## Arrête tout et supprime tous les volumes de données
	$(COMPOSE) $(ALL) down -v

ps: ## État des conteneurs
	$(COMPOSE) $(ALL) ps

logs: ## Suit les logs (make logs s=orders)
	$(COMPOSE) $(ALL) logs -f $(s)

lint: ## Lint du code Python
	ruff check .

fmt: ## Formate le code Python
	ruff format .
