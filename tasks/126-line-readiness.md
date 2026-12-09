# 126 Line readiness: how well Racklore knows this line, and the short list that makes it better

Why (buyer panel, Dec 8): "Our data is a mess" and "I won't trust it until I see it on my own files" were top reasons to pass. Show the plant exactly what Racklore knows, what is missing, and the 10 fixes that matter most, instead of asking them to clean everything.

This brief OWNS: `packages/rules/src/rules/readiness.py` (new, deterministic scoring) + tests, `packages/store/src/store/readiness.py` (read-only queries) + tests, `services/api/src/api/routes/readiness.py` + tests, `apps/web/app/lines/[id]/readiness/**`, `apps/web/features/readiness/**`, `tests/e2e/test_readiness.py`, `docs/screenshots/126/**`. No migration.

## What it does
- A readiness score per line (0-100) built from parts with weights shown: machines with a manual, PLC project loaded, parts with a normalized catalog number, spares with stock and location, fault history months, KPI feed connected, line main guides per machine, stewards set (brief 121).
- **Top 10 fixes**, ranked by how many answers each unlocks ("Upload the manual for the Line 2 labeller: 14 past faults would get a cited answer").
- "What I can answer today" vs "what I can't yet", in plain words, per machine.
- Shows in the cockpit (via integration notes) and in the trial day-25 report (brief 107) as before/after.

## Done means (specific)
Rules tests for scoring and ranking. e2e: a messy seeded line scores low, uploading one manual raises the score and moves that fix off the list.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
