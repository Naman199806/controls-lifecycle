# One-command dev workflow. Needs Docker (compose v2), Python 3.12 with the packages installed
# editable (see .github/workflows/ci.yml), and Node 22 for apps/web.
PYTHON ?= python
COMPOSE := docker compose -f infra/docker-compose.yml
PY_SUITES := packages/parser packages/rules packages/ai packages/jobqueue packages/store \
	services/api services/worker services/collector db/tests tests/contracts tests/e2e infra/tests

.PHONY: up down build logs test test-py test-web lint-imports openapi openapi-check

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
