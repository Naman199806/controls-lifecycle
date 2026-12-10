# 138 Go live in 30 minutes: a doctor that says exactly what is missing

Why (goal doc, blocker 1): nothing runs live. Brief 63 built the free stack (Render + Netlify + Supabase, `docs/runbooks/deploy-free.md`), but it has never been stood up: Naman has to create accounts and set about 15 values, and nothing tells him which one is wrong when it fails. A pilot cannot start on browser sample data.

Own: `scripts/doctor.py` (new), `services/api/src/api/routes/doctor.py` (new), `apps/web/app/admin/go-live/**` (new), `apps/web/features/go-live/**` (new), `infra/render/render.yaml`, `docs/runbooks/go-live.md` (new), `.github/workflows/deploy-staging.yml` (smoke step only), tests under your own names.

- **`python scripts/doctor.py`** (and `GET /admin/doctor`, platform admins only) runs every check the live stack needs and prints one line each, pass or fail, with the exact fix. Checks: each required env var is **present** (never print values; show the name and "set" / "missing"), `DATABASE_URL` connects, migrations are at the repo's latest number, Supabase JWKS loads, storage bucket reads and writes a 1-byte test object then deletes it, `JOBS_MODE` is consistent with Redis being set or not, CORS allows the web origin, the web build points at this API (`NEXT_PUBLIC_INGEST_URL`). Exit code 0 only when all pass.
- **`/admin/go-live`** page shows the same list as a checklist, refreshable, with a "copy diagnosis" button that copies the names and results only.
- **`docs/runbooks/go-live.md`**: a 30-minute path for Naman, in order, numbered, with what to click on each site (Render sign-in with GitHub, Blueprint from `infra/render/render.yaml`, the env values and where each comes from in Supabase, Netlify env for the demo site), ending with "run the doctor, all green". Every account is one he creates himself; secrets go only into host dashboards. Check current Render and Netlify docs for the wording and note the date checked.
- Review `render.yaml` against the runbook and fix anything stale (the image must include `packages/cad` and `packages/reports`, like `services/api/Dockerfile` now does).
- The deploy workflow ends by calling `/ready` and the doctor endpoint (with the admin key from a GitHub secret) and fails with the doctor's list.
- Tests: every check with a fake environment (missing var, bad URL, wrong migration level, storage refused), and that no output ever contains a value.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
