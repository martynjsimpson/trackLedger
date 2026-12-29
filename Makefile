# TrackLedger development tasks.
#
# `make verify` is the documented local verification command required by
# TECHNICAL_ARCHITECTURE.md §3.1 and used as a release gate. It is completed in
# work item W10, once there is a frontend and a container stack to verify;
# targets that are not implemented yet say so rather than silently passing.
#
# Run `make help` for the current list.

SHELL := /bin/bash
.DEFAULT_GOAL := help

# Disposable PostgreSQL for integration tests. A non-standard host port, so it
# cannot collide with a PostgreSQL the developer already runs. It must also differ
# from the port compose.dev.yaml publishes, so a test run cannot reach the
# development database; backend/tests/test_compose_safety.py asserts the defaults.
DEV_DB_CONTAINER := trackledger-dev-db
TEST_DB_PORT     ?= 55432
DEV_DB_USER      := trackledger
DEV_DB_NAME      := trackledger_test
DEV_DB_PASSWORD  := devpass
DEV_DB_IMAGE     := postgres:16

# DEV_DB_PORT belongs to compose.dev.yaml. It is read here only to refuse an
# override of either variable that would put both databases on one port. The
# fallback is that file's default. make does not read .env.
ifeq ($(TEST_DB_PORT),$(or $(DEV_DB_PORT),55433))
$(error TEST_DB_PORT and DEV_DB_PORT are both $(TEST_DB_PORT). The test database is reset by tests, so give them different ports)
endif

# Credentials here are for a throwaway local container that holds no real data
# and publishes only to localhost. Never reuse them anywhere else.
#
# DEFAULT_TEST_DATABASE_URL in backend/tests/database_probe.py is a copy of the
# URL composed below. It is what pytest probes when TRACKLEDGER_TEST_DATABASE_URL
# is unset, which is how a bare `pytest` and `make` agree on whether a database
# exists. Neither side can be computed from the other, so changing DEV_DB_USER,
# DEV_DB_PASSWORD, TEST_DB_PORT or DEV_DB_NAME means changing that constant too.
# If they drift, the symptom is integration tests skipping rather than erroring.
# The consequence for a developer running pytest directly, which falls back to
# that URL and resets whatever database is listening there, is written up in
# CONTRIBUTING.md, "The test database".
export TRACKLEDGER_TEST_DATABASE_URL := postgresql+psycopg://$(DEV_DB_USER):$(DEV_DB_PASSWORD)@127.0.0.1:$(TEST_DB_PORT)/$(DEV_DB_NAME)

.PHONY: help
help: ## Show available targets
	@echo "TrackLedger development tasks"
	@echo
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'
	@echo
	@echo "Integration tests need the disposable test database:  make dev-db"

# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

.PHONY: verify
verify: verify-backend verify-frontend verify-compose ## Run every check CI runs
	@echo
	@echo "All verification checks passed."
	@echo "Not covered here: the container stack smoke test. Run 'make stack' then 'make smoke'."

.PHONY: verify-frontend
verify-frontend: ## Frontend lint, type check, tests and production build
	cd frontend && npm run lint
	cd frontend && npm run typecheck
# Before the build, deliberately: a failing assertion should stop the run
# without first spending time bundling. Tests render through react-dom/server
# and need no browser, so there is nothing to start first.
	cd frontend && npm run test
	cd frontend && npm run build

.PHONY: verify-compose
verify-compose: ## Validate both Compose files
	GHCR_OWNER=example TRACKLEDGER_VERSION=0.0.0 BIND_ADDRESS=127.0.0.1 \
		MUSIC_PATH=$(PWD)/fixtures/music DB_DATA_PATH=/tmp/verify-db \
		ASSETS_PATH=/tmp/verify-assets DB_PASSWORD=validation-only \
		DB_API_PASSWORD=validation-only DB_WORKER_PASSWORD=validation-only \
		TRACKLEDGER_OWNER_PASSWORD=validation-only \
		docker compose -f docker-compose.yml config -q
	docker compose -f compose.dev.yaml config -q
	@echo "Both Compose files are valid."

.PHONY: stack
stack: ## Build and start the local development stack
	mkdir -p .scratch/postgres .scratch/assets
	docker compose -f compose.dev.yaml up -d --build --wait
	@echo
	@echo "TrackLedger is running at http://localhost:$${WEB_PORT:-8080}"

.PHONY: stack-down
stack-down: ## Stop the development stack, keeping its persistent data
	docker compose -f compose.dev.yaml down

.PHONY: stack-destroy
stack-destroy: ## Stop the development stack and delete its persistent data
	docker compose -f compose.dev.yaml down -v
	@echo "Stack removed. Its data directories under .scratch/ are left in place;"
	@echo "delete them yourself if you want a completely clean slate."

.PHONY: stack-logs
stack-logs: ## Follow the development stack's logs
	docker compose -f compose.dev.yaml logs -f

.PHONY: smoke
smoke: ## Run the smoke test on the development stack; clears its approvals
	./scripts/smoke-test.sh http://127.0.0.1:$${WEB_PORT:-8080} fixtures/music

.PHONY: verify-backend
verify-backend: ## Backend lint, format check, type check and tests
	cd backend && uv run ruff check .
	cd backend && uv run ruff format --check .
	cd backend && uv run mypy
	cd backend && uv run pytest

.PHONY: test
test: ## Backend tests only
	cd backend && uv run pytest

.PHONY: test-unit
test-unit: ## Backend tests that need no database
	cd backend && uv run pytest -m 'not integration'

.PHONY: test-integration
test-integration: ## Backend tests that need PostgreSQL
	cd backend && uv run pytest -m integration

.PHONY: coverage
coverage: ## Backend tests with a coverage report
	cd backend && uv run pytest --cov --cov-report=term-missing

.PHONY: lint
lint: ## Lint and format-check the backend
	cd backend && uv run ruff check .
	cd backend && uv run ruff format --check .

.PHONY: format
format: ## Apply formatting and safe lint fixes to the backend
	cd backend && uv run ruff check --fix .
	cd backend && uv run ruff format .

.PHONY: typecheck
typecheck: ## Type-check the backend
	cd backend && uv run mypy

# ---------------------------------------------------------------------------
# Test database
# ---------------------------------------------------------------------------
#
# A throwaway container, not the production stack. The production stack is
# defined in docker-compose.yml and arrives in work item W8; the local
# development stack is compose.dev.yaml, in W7.

.PHONY: dev-db
dev-db: ## Start a disposable PostgreSQL for integration tests
	@if [ -n "$$(docker ps -q -f name=^$(DEV_DB_CONTAINER)$$)" ]; then \
		echo "$(DEV_DB_CONTAINER) is already running on port $(TEST_DB_PORT)."; \
	else \
		docker rm -f $(DEV_DB_CONTAINER) >/dev/null 2>&1 || true; \
		echo "Starting $(DEV_DB_CONTAINER) ($(DEV_DB_IMAGE)) on port $(TEST_DB_PORT)..."; \
		docker run -d --name $(DEV_DB_CONTAINER) \
			-e POSTGRES_USER=$(DEV_DB_USER) \
			-e POSTGRES_PASSWORD=$(DEV_DB_PASSWORD) \
			-e POSTGRES_DB=$(DEV_DB_NAME) \
			-p 127.0.0.1:$(TEST_DB_PORT):5432 \
			$(DEV_DB_IMAGE) >/dev/null; \
		printf "Waiting for readiness"; \
		for i in $$(seq 1 60); do \
			if docker exec $(DEV_DB_CONTAINER) pg_isready -U $(DEV_DB_USER) -d $(DEV_DB_NAME) >/dev/null 2>&1; then \
				echo " ready."; break; \
			fi; \
			printf "."; sleep 1; \
		done; \
	fi
	@echo "TRACKLEDGER_TEST_DATABASE_URL=$(TRACKLEDGER_TEST_DATABASE_URL)"

.PHONY: dev-db-stop
dev-db-stop: ## Stop and remove the test database, discarding its data
	docker rm -f $(DEV_DB_CONTAINER) >/dev/null 2>&1 || true
	@echo "$(DEV_DB_CONTAINER) removed."

.PHONY: dev-db-shell
dev-db-shell: ## Open psql against the test database
	docker exec -it $(DEV_DB_CONTAINER) psql -U $(DEV_DB_USER) -d $(DEV_DB_NAME)

.PHONY: dev-db-reset
dev-db-reset: ## Drop and recreate the test database schema
	docker exec $(DEV_DB_CONTAINER) psql -U $(DEV_DB_USER) -d $(DEV_DB_NAME) \
		-c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'
	@echo "Schema reset."

# ---------------------------------------------------------------------------
# Database migrations
# ---------------------------------------------------------------------------

.PHONY: migrate
migrate: ## Apply migrations to the test database
	cd backend && DATABASE_URL='$(TRACKLEDGER_TEST_DATABASE_URL)' uv run trackledger migrate

.PHONY: migrate-status
migrate-status: ## Report migration state of the test database
	cd backend && DATABASE_URL='$(TRACKLEDGER_TEST_DATABASE_URL)' uv run trackledger migrate --status

.PHONY: migration
migration: ## Autogenerate a migration from model changes (MESSAGE="...")
	@if [ -z "$(MESSAGE)" ]; then \
		echo 'Provide a message, for example: make migration MESSAGE="add catalogue tables"'; \
		exit 2; \
	fi
	cd backend && DATABASE_URL='$(TRACKLEDGER_TEST_DATABASE_URL)' \
		uv run alembic revision --autogenerate -m "$(MESSAGE)"
	@echo
	@echo "Review the generated migration before committing it. Autogenerate does"
	@echo "not detect everything, and a migration is history once it is released."

.PHONY: config-check
config-check: ## Validate configuration and print a redacted summary
	cd backend && uv run trackledger config-check

.PHONY: clean
clean: ## Remove caches and build artefacts
	find . -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
	rm -rf backend/.pytest_cache backend/.ruff_cache backend/.mypy_cache
	rm -rf backend/.coverage backend/htmlcov backend/dist backend/build
	@echo "Cleaned."
