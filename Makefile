# One-command dev workflow. Needs Docker (compose v2), Python 3.12 with the packages installed
# editable (see .github/workflows/ci.yml), and Node 22 for apps/web.
PYTHON ?= python
COMPOSE := docker compose -f infra/docker-compose.yml
PY_SUITES := packages/parser packages/rules packages/ai packages/jobqueue packages/store \
	services/api services/worker services/collector db/tests tests/contracts tests/e2e infra/tests

.PHONY: up down build logs test test-py test-web lint-imports openapi openapi-check \
	dev dev-check dev-install dev-link dev-down dev-ci test-fast first-week

## Start postgres, redis, one-shot migrate, api, worker and web (rebuilds images).
up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

build:
	$(COMPOSE) build

logs:
	$(COMPOSE) logs -f --tail=100

## Every test suite: Python packages/services/db/contracts/e2e/infra, then the web app.
test: test-py test-web

test-py:
	$(PYTHON) -m pytest -q $(wildcard $(PY_SUITES))

test-web:
	cd apps/web && npm test

lint-imports:
	lint-imports

openapi:
	$(PYTHON) scripts/export_openapi.py

openapi-check:
	$(PYTHON) scripts/export_openapi.py --check

# ---- Your first day (brief 299, docs/onboarding/first-day.md) ----------------------------------------------------
# `make dev` needs Python 3.12 (venv active), Node 22 and either Docker or a DATABASE_URL. Run `make dev-check` first:
# it says exactly what is missing. On Windows run make inside WSL 2 (or call scripts/dev/dev.py directly).

## What is missing on this machine for `make dev`, with the fix for each.
dev-check:
	$(PYTHON) scripts/dev/dev.py check

## Install every Python package editable and the web dependencies (once).
dev-install:
	$(PYTHON) -m pip install -e packages/parser -e packages/rules -e packages/ai -e packages/jobqueue -e packages/store \
		-e packages/cad -e packages/reports \
		-e packages/integrations/copia -e packages/integrations/sparetech -e packages/integrations/plantkit -e services/worker -e services/api -e "services/collector[dev]" -e services/plantsim \
		httpx "psycopg[binary]" uvicorn asyncua pytest
	cd apps/web && npm ci

## The whole platform on sample data: postgres + migrations + demo seed, API, worker, sample line, collector, web.
dev:
	$(PYTHON) scripts/dev/dev.py up

## A one-time sign-in link for the demo owner (after you entered the email on /login).
dev-link:
	$(PYTHON) scripts/dev/dev.py link

## Stop postgres and redis that `make dev` started with Docker.
dev-down:
	$(PYTHON) scripts/dev/dev.py down

## Start everything headless, wait until web, API and live data are healthy, stop. CI runs this in the devcontainer.
dev-ci:
	$(PYTHON) scripts/dev/dev.py up --headless

## Run only the tests your change needs, picked from the changed files (the same choice CI makes).
test-fast:
	$(PYTHON) scripts/dev/test_fast.py

## A first-week exercise: `make first-week N=1` (1 stop reason, 2 KPI, 3 tag rule, 4 page, 5 webhook).
first-week:
	$(PYTHON) -m pytest -q --import-mode=importlib docs/onboarding/exercises/$(N)-*/check.py
