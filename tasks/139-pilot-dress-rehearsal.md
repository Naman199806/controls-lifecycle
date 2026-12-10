# 139 Pilot dress rehearsal: one synthetic plant through all 30 days, on the real stack

Why (goal doc, blocker 2): every pilot step was built and tested on its own, mostly against mocks or in-memory stores. No one has run the whole pilot end to end on the real API, Postgres and job runner. The first real plant must not be the first full run.

Own: `scripts/rehearse_pilot.py` (new), `tests/e2e/test_pilot_rehearsal.py` (new), `data/rehearsal/**` (new synthetic plant), `docs/runbooks/pilot-rehearsal.md` (new), and fixes inside the feature folders where the rehearsal breaks (list each in the PR; if a fix is in a shared file, write it as an Integration note).

- **A synthetic plant**, "Lakeside Bottling, Line 2", that looks like real exports: a CMMS work-order CSV with typical mess (mixed date formats, free-text failure notes, duplicate rows), a downtime/stop log with 60 days of history, one L5X controller file, two PDF-like manuals as text fixtures, a spare-parts list. All invented; no real company names.
- **`python scripts/rehearse_pilot.py --api URL`** walks the pilot as a plant would, through the public API only, with a simulated clock: IT review signed off → day 1 import (no cleanup) → day-one report → 30 days of stops replayed with a tech opening troubleshoot on each, confirming or rejecting answers, logging the fix → day-25 results report → case study draft (brief 136) → approval link. It prints a step-by-step pass/fail table and writes `rehearsal-report.md`.
- It runs against the local stack (`infra/docker-compose.yml`, inline jobs) in CI-style e2e, and against staging when `--api` is given.
- Fix what breaks, smallest change each, in the owning feature. The PR lists every break found, its fix, and anything left open.
- The day-25 report's MTTR and repeat-stop numbers must match the values computed by hand for the synthetic data (put the hand calculation in the runbook).

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
