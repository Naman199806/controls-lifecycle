# 127 Try it in five minutes: a sample messy plant to explore, and a files-only trial that connects to nothing

Why (buyer panel, Dec 8): plants won't start an IT review for a tool they haven't seen work on messy, real-looking data. Let them see it work first, with no signup and no connection, then try their own files without touching the network.

This brief OWNS: `db/migrations/0056_sandbox.sql` (sandbox_session: short-lived tenant created from a template, expires after 24 hours), `packages/store/src/store/sandbox.py` + tests, `services/api/src/api/routes/sandbox.py` + tests (rate limited, no auth, no AI calls beyond FakeLLM-style canned answers or capped real calls with a per-session budget), `data/sandbox/**` (synthetic messy plant: legacy PLC exports with odd tags, a spares sheet with typos and merged cells, a CMMS export with free-text work orders, a discontinued drive, manuals excerpts written by us), `apps/web/app/try/**`, `apps/web/features/sandbox/**`, `tests/e2e/test_sandbox.py`, `docs/screenshots/127/**`. Landing links go in integration notes.

## What it does
1. **/try**: one click opens a private sandbox copy of "Riverside Packaging, Line 2" (fictional). A guided path: a fault happens → the fix with the PLC rung, manual page and spare status, each cited → the discontinued drive with no spare → the cockpit. Visitors can click anywhere.
2. **Files-only trial**: a signed-up user uploads their own exports (brief 118 import) into a trial workspace that has no collector, no live connection and no network access to the plant. The security pack (brief 116) says so in one paragraph IT can approve quickly.
3. Sandboxes and their data delete themselves after 24 hours; a counter shows when.

## Rules
All sandbox data is synthetic and written by us; no real company names or logos. No tracking cookies.

## Done means (specific)
e2e: create a sandbox, walk the guided path through the API, confirm expiry cleanup. Rate-limit test. Browser test of /try at 1440 and 390.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
