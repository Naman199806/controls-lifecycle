# 151 Free tier, pilot-proof: cold starts, lost jobs and a clear status

Why (goal doc blocker 1; `docs/runbooks/deploy-free.md`): on the free Render tier the API sleeps after 15 idle minutes, the first request takes about a minute, and inline jobs running when it sleeps or redeploys are lost with their status. For a demo that is a nuisance; in a pilot, a tech at 2 a.m. sees a spinner and gives up, and an upload silently disappears.

Own: `services/api/src/api/core/inline_jobs.py`, `packages/jobqueue/**` (job status persistence only; KINDS stays shared), `apps/web/lib/api/**` (retry and wake handling), `apps/web/features/server-status/**` (new), `.github/workflows/keep-warm.yml` (new), `db/migrations/0067_job_status.sql` (new), `docs/runbooks/deploy-free.md`, tests under your own names.

- **Job status in Postgres** (migration 0067) instead of memory when `JOBS_MODE=inline`, so a restart knows which jobs were running. On start, jobs left "running" are marked "interrupted" and, when safe (imports are idempotent by file hash), re-queued once automatically; otherwise the uploader sees "interrupted, upload again" with one click.
- **Waking up, said plainly**: the web app detects a cold API (timeout on the first call, then a `/health` probe), shows "Waking the server, about a minute" with a progress hint, and retries; it never shows a generic error for a cold start.
- **Keep warm during pilot hours**: a scheduled GitHub workflow pings `/health` every 10 minutes during the plant's working hours (configurable, default 5:00 to 23:00 in the plant's time zone), within the free tier's monthly hours. Document the arithmetic.
- **Status in the app**: a small indicator in the footer (server up, waking, down) and a one-line note on any page whose data is older than the last successful sync.
- Tests: restart with running jobs, idempotent re-queue, cold-start handling in the web client (fake timers), the keep-warm schedule maths.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
