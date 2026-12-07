# 32 Deployment: containers and a staging pipeline

Goal: one command builds everything; staging deploys from main automatically once accounts exist.

Own: `infra/**` (extend docker-compose), `services/*/Dockerfile`, `apps/web/Dockerfile`, `.github/workflows/deploy-staging.yml`
(new, separate from ci.yml), `docs/runbooks/deploy.md`, `Makefile` (new, root).

- Dockerfiles: multi-stage, non-root user, pinned base images (python:3.12-slim, node:22-alpine), healthchecks,
  only the packages each service needs (api: parser, rules, ai, jobqueue, store; worker: same; web: Next standalone).
- `make up` (compose: postgres + redis + api + worker + web, migrations applied by a one-shot `migrate` service),
  `make test` (all suites), `make lint-imports`, `make openapi`.
- Staging target: Fly.io for api/worker (fly.api.toml, fly.worker.toml), Vercel for web, Supabase for Postgres,
  Upstash/Fly Redis. Write configs and the workflow so it is DISABLED until secrets exist (job `if:` on a repo
  variable `STAGING_ENABLED == 'true'`). No secrets in the repo.
- Image size targets in the runbook; `docker build` for each service must succeed in a CI job (add it to the deploy
  workflow, runs on PRs touching Dockerfiles).
