---
type: process
status: verified
verified: 2026-12-20 @ 4e71a511
description: A merged change reaches staging, the schema moves forward additively, and one command rolls the build back.
consumes: []
produces: []
---

# Deploy and rollback

A merged change reaches staging, the schema moves forward additively, and one command rolls the build back.

## Input → Movement → Output

Input: a merge to main and the migration files. Movement: CI, migration check, a manual staging deploy of the API and web, smoke test, roll back on demand. Output: a running release and a known previous one.

## Why this shape

Migrations stay one release backward-compatible, so a rollback only changes which build serves traffic and never touches the database.

## Steps

1. CI runs on every PR (`.github/workflows/ci.yml`, `ci-browser.yml`); nothing merges red. Every install and image uses the exact versions in `constraints.txt` (`scripts/ci/constraints.py lock` after a new dependency; `dependency-refresh.yml` tries newer ones weekly). Job `guards` also fails on a key-shaped literal before Netlify's secret scan would (`scripts/ci/check_key_shapes.py`).
2. `.github/workflows/deploy-migrations.yml` checks every new migration is backward-compatible for one release (`deploy/migration_check.py`) and runs the `deploy/` tests on the PR.
3. Staging deploys are manual: Actions, deploy-staging, Run workflow (`.github/workflows/deploy-staging.yml`, target `free`: API on Render via `infra/render/render.yaml` with health path `/ready`, web on Netlify via `apps/web/netlify.toml`, Postgres and Auth on Supabase; target `fly` is the paid shape). `migrate` applies new migrations to Supabase first.
4. `deploy/staging_smoke.py` checks both halves are up.
5. Rollback: `python deploy/release.py rollback` (`deploy/release.py:31`, workflow `deploy-rollback.yml`); restore drills run in `deploy-restore-drill.yml`.

## If you change this

- **Hits:** `constraints.txt` (a new dependency needs a new pin), `scripts/ci/`, workflows under `.github/workflows/deploy-*.yml`, `infra/`, `deploy/`, the runbooks in `docs/runbooks/`.
- **Does not hit:** feature code and tests (deploy never edits them).

## Points in from outside

- **Netlify and Render dashboards** hold environment variables (`NEXT_PUBLIC_*`, API secrets) that are not in git; a rename in code needs a matching change there.
- **GitHub Actions secrets** (`RENDER_API_KEY`, `RENDER_SERVICE_ID`, `NETLIFY_AUTH_TOKEN`, `NETLIFY_SITE_ID`, database URL) are read by `deploy/release.py` and the deploy workflows.
- **Supabase** project settings are changed by hand and by migrations only.

## Surfaces

| Surface | Role |
|---|---|
| GitHub Actions | runs it |
| Render | hosts the API |
| Netlify | hosts the web |
| Supabase | hosts Postgres and Auth |

## See

- Source: [docs/runbooks/deploy.md](../../docs/runbooks/deploy.md), [docs/runbooks/restore.md](../../docs/runbooks/restore.md)
