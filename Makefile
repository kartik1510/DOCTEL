# DocIntel — Makefile (entry point for local dev)
# Implements MTS §6 (Engineering Rules) and Phase 6 §7 (Development Environment)

# ----- Configuration -----
PYTHON ?= python3.12
POETRY ?= poetry
PNPM ?= pnpm
# The application services (api, web, worker, beat) live behind the
# "dev-tools" compose profile. Including it here means `make up`, `make ps`,
# `make logs` and `make down` all operate on the FULL stack rather than
# silently bringing up infrastructure only.
DOCKER_COMPOSE ?= docker compose --profile dev-tools

APP_API := apps/api
APP_WORKERS := apps/workers
APP_MCP := apps/mcp_server
APP_WEB := apps/web

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z0-9_.-]+:.*?## / {printf "\033[36m%-22s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ----- Bootstrap -----

.PHONY: bootstrap
bootstrap: ## First-time bootstrap: env, deps, pre-commit
	@./scripts/bootstrap.sh

.PHONY: install
install: ## Install all dependencies (Python + Node)
	@echo ">> Installing Python dependencies"
	@cd $(APP_API) && $(POETRY) install --no-interaction
	@cd $(APP_WORKERS) && $(POETRY) install --no-interaction
	@cd $(APP_MCP) && $(POETRY) install --no-interaction
	@echo ">> Installing Node dependencies"
	@$(PNPM) install --frozen-lockfile

.PHONY: install-ocr
install-ocr: ## Add paddlepaddle/paddleocr (heavy; opt-in)
	@echo ">> Installing Python dependencies with OCR extras (paddlepaddle/paddleocr)"
	@cd $(APP_API) && DOCINTEL_INSTALL_OCR=1 $(POETRY) install --no-interaction --extras ocr
	@cd $(APP_WORKERS) && DOCINTEL_INSTALL_OCR=1 $(POETRY) install --no-interaction --extras ocr
	@echo "Verifying paddle import..."
	@cd $(APP_WORKERS) && $(POETRY) run python -c "import paddle; print('paddle', paddle.__version__)" 2>&1 | tail -5
	@cd $(APP_WORKERS) && $(POETRY) run python -c "from paddleocr import PaddleOCR; print('paddleocr OK')" 2>&1 | tail -5

.PHONY: pre-commit-install
pre-commit-install: ## Install pre-commit hooks
	@$(POETRY) run --directory $(APP_API) pre-commit install

# ----- Local stack -----

.PHONY: up
up: ## Bring up the full local stack (infra + api + web + workers) and migrate
	@$(DOCKER_COMPOSE) up -d
	@echo ">> Waiting for Postgres..."
	@$(DOCKER_COMPOSE) exec -T postgres pg_isready -U docintel -d docintel_dev || sleep 3
	@echo ">> Applying database migrations..."
	@$(DOCKER_COMPOSE) exec -T api sh -c 'cd /app/apps/api && alembic upgrade head' >/dev/null 2>&1 \
		|| echo ">> API not ready yet — run 'make db-upgrade-docker' once it is healthy."
	@echo ">> Stack is up. UI: http://localhost:3000   API docs: http://localhost:8000/docs"

.PHONY: down
down: ## Stop local stack
	@$(DOCKER_COMPOSE) down

.PHONY: down-v
down-v: ## Stop local stack and remove volumes
	@$(DOCKER_COMPOSE) down -v

.PHONY: logs
logs: ## Tail logs from local stack
	@$(DOCKER_COMPOSE) logs -f --tail=200

.PHONY: ps
ps: ## List running services
	@$(DOCKER_COMPOSE) ps

.PHONY: shell
shell: ## Open a shell in the api container
	@$(DOCKER_COMPOSE) exec api bash

# ----- Database -----

.PHONY: db-upgrade
db-upgrade: ## Apply Alembic migrations to head (host toolchain)
	@cd $(APP_API) && $(POETRY) run alembic upgrade head

.PHONY: db-upgrade-docker
db-upgrade-docker: ## Apply Alembic migrations inside the api container (no host Python needed)
	@$(DOCKER_COMPOSE) exec -T api sh -c 'cd /app/apps/api && alembic upgrade head'

.PHONY: db-downgrade
db-downgrade: ## Roll back one Alembic migration
	@cd $(APP_API) && $(POETRY) run alembic downgrade -1

.PHONY: db-revision
db-revision: ## Generate a new Alembic revision (pass m="message")
	@cd $(APP_API) && $(POETRY) run alembic revision --autogenerate -m "$(m)"

.PHONY: db-reset
db-reset: ## Drop and recreate the database (dev only)
	@$(DOCKER_COMPOSE) down -v postgres
	@$(DOCKER_COMPOSE) up -d postgres
	@sleep 5
	@make db-upgrade

.PHONY: db-seed
db-seed: ## Load dev seed data
	@cd $(APP_API) && $(POETRY) run python -m docintel_api.scripts.seed

# ----- Testing -----

.PHONY: test
test: ## Run all tests (unit + integration)
	@cd $(APP_API) && $(POETRY) run pytest -x --tb=short
	@cd $(APP_WORKERS) && $(POETRY) run pytest -x --tb=short
	@cd $(APP_WEB) && $(PNPM) test --run
	@cd $(APP_MCP) && $(POETRY) run pytest -x --tb=short

.PHONY: test-unit
test-unit: ## Run unit tests only
	@cd $(APP_API) && $(POETRY) run pytest tests/unit -x --tb=short
	@cd $(APP_WEB) && $(PNPM) test:unit --run

.PHONY: test-integration
test-integration: ## Run integration tests (requires docker-compose stack up)
	@cd $(APP_API) && $(POETRY) run pytest tests/integration -x --tb=short

.PHONY: test-security
test-security: ## Run security tests (cross-tenant, RBAC)
	@cd $(APP_API) && $(POETRY) run pytest tests/security -x --tb=short

.PHONY: test-e2e
test-e2e: ## Run Playwright end-to-end tests
	@cd $(APP_WEB) && $(PNPM) test:e2e

.PHONY: coverage
coverage: ## Run tests with coverage report
	@cd $(APP_API) && $(POETRY) run pytest --cov=docintel_api --cov-report=term-missing --cov-fail-under=80

# ----- Lint + type-check -----

.PHONY: lint
lint: ## Lint all code
	@cd $(APP_API) && $(POETRY) run ruff check .
	@cd $(APP_API) && $(POETRY) run ruff format --check .
	@cd $(APP_API) && $(POETRY) run mypy src
	@cd $(APP_WORKERS) && $(POETRY) run ruff check .
	@cd $(APP_WORKERS) && $(POETRY) run mypy src
	@cd $(APP_MCP) && $(POETRY) run ruff check .
	@cd $(APP_MCP) && $(POETRY) run mypy src
	@cd $(APP_WEB) && $(PNPM) lint
	@cd $(APP_WEB) && $(PNPM) typecheck

.PHONY: fmt
fmt: ## Format all code
	@cd $(APP_API) && $(POETRY) run ruff format .
	@cd $(APP_API) && $(POETRY) run ruff check --fix .
	@cd $(APP_WORKERS) && $(POETRY) run ruff format .
	@cd $(APP_MCP) && $(POETRY) run ruff format .
	@cd $(APP_WEB) && $(PNPM) format

.PHONY: typecheck
typecheck: ## Type-check all code
	@cd $(APP_API) && $(POETRY) run mypy src
	@cd $(APP_WORKERS) && $(POETRY) run mypy src
	@cd $(APP_MCP) && $(POETRY) run mypy src
	@cd $(APP_WEB) && $(PNPM) typecheck

# ----- Local dev servers -----

.PHONY: api-dev
api-dev: ## Run FastAPI dev server
	@cd $(APP_API) && $(POETRY) run uvicorn docintel_api.main:app --reload --host 0.0.0.0 --port 8000

.PHONY: web-dev
web-dev: ## Run Next.js dev server
	@cd $(APP_WEB) && $(PNPM) dev

.PHONY: worker-dev
worker-dev: ## Run Celery worker
	@cd $(APP_WORKERS) && $(POETRY) run celery -A docintel_workers.celery_app worker --loglevel=info -Q default,ingest,knowledge,connectors,webhooks,notifications,evals,maintenance

.PHONY: beat-dev
beat-dev: ## Run Celery beat scheduler
	@cd $(APP_WORKERS) && $(POETRY) run celery -A docintel_workers.celery_app beat --loglevel=info

# ----- CI -----

.PHONY: ci
ci: lint typecheck test ## Full CI pipeline locally

.PHONY: openapi
openapi: ## Export OpenAPI spec to docs/api/openapi.json
	@cd $(APP_API) && $(POETRY) run python -m docintel_api.scripts.export_openapi

# ----- Cleanup -----

.PHONY: clean
clean: ## Remove build artifacts and caches
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "node_modules" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "dist" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".next" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".turbo" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true