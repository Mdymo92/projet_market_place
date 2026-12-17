COMPOSE := docker compose
ALL := --profile data --profile obs --profile ui

.PHONY: help env up up-all up-core down clean ps logs seed catalog lake-extract lake-extract-catalog lake-staging lake-curated lake-consumption lake black-friday load failover kafka-failover test smoke lint fmt ui ui-test backup restore go-dashboard-as-analyst go-dashboard-as-customer

help: ## List commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

up: env ## Start everything (core + data + obs)
	$(COMPOSE) $(ALL) up -d --build
	@echo "App http://localhost:5173 | Gateway http://localhost:8000 | Kafka UI :8080 | MinIO :9001 | Grafana :3000 | Jaeger :16686"

down: ## Stop all containers (keeps data)
	$(COMPOSE) $(ALL) down

seed: ## Create one test user per role
	$(COMPOSE) exec auth-service python -m app.seed_users

up-all: up ## First run: start everything, wait for the auth service, then create the test users
	$(COMPOSE) up -d --wait auth-service
	$(MAKE) seed

catalog: ## Rebuild the gaming mouse catalog and seed data from data/sources
	python scripts/import_mice.py

lake-extract: ## Spark batch: copy the PostgreSQL business tables into the lake raw zone
	$(COMPOSE) --profile data --profile batch run --rm spark-batch

lake-extract-catalog: ## Spark batch: copy the MongoDB product catalog into the lake raw zone (user analytics_reader)
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw

lake-staging: ## Spark batch: raw -> staging (typed, deduplicated, email hashed), bad rows -> quarantine
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging $(args)

lake-curated: ## Spark batch: staging -> curated (orders, lines, stock per day, sessions, shipments)
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh staging_to_curated

lake-consumption: ## Spark batch: curated -> consumption (KPI tables read by the Dashboard API)
	$(COMPOSE) --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh curated_to_consumption

lake: lake-extract lake-extract-catalog lake-staging lake-curated lake-consumption ## Whole lake batch chain, in order

black-friday: ## Demo: 90 s of black friday traffic (x10), the streaming job raises order_spike alerts
	$(COMPOSE) --profile data run -d --rm --no-deps --name market-black-friday -e MODE=black_friday generator
	sleep 90; docker stop market-black-friday

load: ## Load test of the order Saga (k6, 60 s), then the integrity checks in PostgreSQL (see docs/performance.md)
	bash ci/load/run.sh

failover: ## High availability: orders through Kong while an orders instance is stopped, then killed (docs/haute-disponibilite.md)
	bash ci/load/failover.sh

kafka-failover: ## High availability: one Kafka broker of 3 stopped, orders still paid and published (BROKER=kafka-2 to pick another)
	bash ci/load/kafka-failover.sh

test: ## All tests: each service, then the cross-service checks (no Docker needed)
	bash scripts/test_all.sh

smoke: ## Start the whole platform and run the end-to-end checks (ci/smoke-test.sh)
	bash ci/smoke-test.sh

ui: ## Run the web app in dev mode on :5173 (needs Node 22 and the stack up)
	cd ui && npm install && npm run dev

ui-test: ## Web app: lint, type check, unit tests, build
	cd ui && npm ci && npm run lint && npm run typecheck && npm test && npm run build

backup: ## Dump PostgreSQL and MongoDB into ./backups
	./scripts/backup.sh

restore: ## Restore the latest dumps from ./backups
	./scripts/restore.sh

go-dashboard-as-analyst: ## Demo auth: analyst token -> GET /v1/dashboard/summary -> 200
	@bash scripts/dashboard_as.sh analyst@market.local SEED_ANALYST_PASSWORD

go-dashboard-as-customer: ## Demo auth: customer token -> GET /v1/dashboard/summary -> 403
	@bash scripts/dashboard_as.sh client36@example.com SEED_CUSTOMER_PASSWORD

# ---------------------------------------------------------------------------
# Convenience commands: shortcuts for a docker compose or ruff command.
# Not needed to run the project; the commands above do the real work.
# ---------------------------------------------------------------------------

env: ## Create .env from the example (first run only)
	@test -f .env || (cp .env.example .env && echo ".env created: change the passwords")

up-core: env ## Start databases, Kafka, gateway and services only
	$(COMPOSE) up -d --build

clean: ## Stop and delete all data volumes
	$(COMPOSE) $(ALL) down -v

ps: ## Container status
	$(COMPOSE) $(ALL) ps

logs: ## Follow logs (make logs s=orders)
	$(COMPOSE) $(ALL) logs -f $(s)

lint: ## Lint Python code
	ruff check .

fmt: ## Format Python code
	ruff format .
