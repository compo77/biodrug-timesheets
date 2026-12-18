# Biodrug timesheets – common developer / ops commands.
# Usage: `make help`

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
PORT   ?= 8000
IMAGE  ?= biodrug-timesheets
FLASK  := $(BIN)/flask --app wsgi

.DEFAULT_GOAL := help
.PHONY: help venv install dev run init-db seed-demo create-admin test lint fmt \
        docker-build docker-up docker-down docker-logs docker-shell clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

venv: ## Create the virtualenv
	$(PYTHON) -m venv $(VENV)

install: venv ## Install runtime dependencies
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements.txt

dev: venv ## Install runtime + development dependencies
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements-dev.txt

run: ## Run the development server on $(PORT)
	$(FLASK) run --debug --port $(PORT)

init-db: ## Create database tables
	$(FLASK) init-db

seed-demo: init-db ## Load demo users and data (local testing only)
	$(FLASK) seed-demo

create-admin: init-db ## Create an administrator (interactive)
	$(FLASK) create-admin

test: ## Run the test suite
	$(BIN)/pytest

lint: ## Lint with ruff
	$(BIN)/ruff check app tests wsgi.py

fmt: ## Auto-format and fix lint issues
	$(BIN)/ruff check --fix app tests wsgi.py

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
