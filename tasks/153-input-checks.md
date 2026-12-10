# 153 Input checks: catch a wrong entry before it bends the numbers

Why: one 900-minute stop typed instead of 90, or a reading in the wrong unit, moves MTTR and the impact number (brief 140) more than a month of real work. MaintainX's Smart Input Checks flags unusual readings; ours covers what feeds our numbers. Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/rules/src/rules/input_checks.py` (new) + tests, `services/api/src/api/routes/input_checks.py` (new), `packages/store/src/store/input_checks.py` (new), `db/migrations/0069_input_checks.sql` (new, only if you store dismissals), `apps/web/features/input-checks/**` (new), tests under your own names.

- **Checks, all fixed rules** with the line's own history: stop duration beyond the line's 99th percentile or above 8 hours; a stop that overlaps another stop on the same machine; a stop logged on a machine of another line; a process reading outside 4 robust standard deviations (median and MAD) of that parameter's last 90 days or outside its physical limits; a production count above the machine's rated rate; end before start.
- **Before saving**: forms that create stops, readings or counts call a check endpoint and show "This looks unusual: 900 min is longer than any stop on this line (max 210). Save anyway or fix it." The person decides; nothing is blocked.
- **After import**: a summary of flagged rows in any import (briefs 118, 145), each with keep / fix / exclude; brief 140's impact rule counts excluded rows in its checks.
- Every flag says which rule and which numbers. Tests per rule on synthetic data, plus no history.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
