# 63 Zero-cost staging deployment (real API + worker, no sample data)

Why: the demo runs on sample data only. A pilot needs the real stack running, and Naman has no budget, so staging must run on free tiers.

Own: `infra/render/**` (new) or `infra/koyeb/**` (pick ONE free host and explain why), `services/api/src/api/main.py`, `services/api/src/api/core/inline_jobs.py` (new),
`services/worker/src/worker/local.py`, `apps/web/netlify.toml`, `.github/workflows/deploy-staging.yml`, `docs/runbooks/deploy-free.md` (new), `tests/e2e/test_inline_jobs.py`.

- **No Redis, no separate worker on staging**: add `JOBS_MODE=inline`. The API runs jobs in a bounded background thread pool in-process through the existing jobqueue dispatcher (`set_dispatcher`), with job status in Postgres or memory. Default stays Celery/Redis. Tests for both.
- **Documents**: Supabase Storage through the existing S3DocumentStore (`S3_ENDPOINT_URL`), free tier. **Database and auth**: the existing Racklore Supabase project.
- **API host**: a free web service tier (Render or Koyeb; verify current free-tier terms in their docs and note limits: sleep on idle, cold start). Dockerfile-based. Health check `/ready`.
- **Web**: Netlify site points to the API (`NEXT_PUBLIC_INGEST_URL`) and Supabase (`NEXT_PUBLIC_SUPABASE_URL`, anon key) via env, so real sign-in works. Keep a mock-mode demo site possible (env unset).
- **Runbook**: every account Naman must create himself (he signs up and pastes secrets into the host dashboards; never into the repo or chat), every env var, how to deploy, smoke test, roll back. No secret values anywhere in git.
- Keep the deploy workflow manual (`workflow_dispatch`).

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (only brief 63 may edit it), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/**` (nav), `data/taxonomy/equipment.yml` and `db/migrations/0015_all_equipment.sql` (already merged: use them, do not change them).
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only, no real customer data). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms in the review queue, fixed rules decide. No LLM or network in tests (FakeLLM, fake fetchers). Commit, push, open the PR. Final report under 200 words.
