# Biodrug timesheets – common developer / ops commands.
# Usage: `make help`

# Dependencies are managed with uv (https://docs.astral.sh/uv/): pyproject.toml + uv.lock.
# uv downloads the Python version pinned in .python-version, so the system/conda Python
# does not matter.
UV     ?= uv
PORT   ?= 8000
IMAGE  ?= biodrug-timesheets
# --no-sync: app commands use the environment as `make install` / `make dev` left it.
FLASK  := $(UV) run --no-sync flask --app wsgi

.DEFAULT_GOAL := help
.PHONY: help install dev lock upgrade run init-db seed-demo create-admin test lint fmt \
        docker-build docker-up docker-down docker-logs docker-shell clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

install: ## Create .venv with the runtime dependencies from uv.lock
	$(UV) sync --frozen --no-dev

dev: ## Create .venv with runtime + development dependencies
	$(UV) sync --frozen

lock: ## Update uv.lock after editing pyproject.toml
	$(UV) lock

upgrade: ## Upgrade the locked versions of indirect dependencies
	$(UV) lock --upgrade

run: ## Run the development server on $(PORT)
	$(FLASK) run --debug --port $(PORT)

init-db: ## Create database tables
	$(FLASK) init-db

seed-demo: init-db ## Load demo users and data (local testing only)
	$(FLASK) seed-demo

create-admin: init-db ## Create an administrator (interactive)
	$(FLASK) create-admin

test: ## Run the test suite
	$(UV) run pytest

lint: ## Lint with ruff
	$(UV) run ruff check app tests wsgi.py

fmt: ## Auto-format and fix lint issues
	$(UV) run ruff check --fix app tests wsgi.py

docker-build: ## Build the Docker image
	docker build -t $(IMAGE) .

docker-up: ## Start the app with docker compose (detached)
	docker compose up -d --build

docker-down: ## Stop the docker compose stack
	docker compose down

docker-logs: ## Follow container logs
	docker compose logs -f app

docker-shell: ## Open a shell in the running app container
	docker compose exec app sh

clean: ## Remove caches and the local database
	rm -rf .pytest_cache .ruff_cache instance
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
