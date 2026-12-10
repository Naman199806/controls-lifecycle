# 157 What changed this week, and why

Why: MaintainX's Performance and Trend Analyst says what changed but not why. We can say why, because we see fault codes, the fault logic and PLC changes (briefs 92, 97) that a CMMS cannot. Source: `MaintainX and Racklore, side by side` (Dec 10), which compares MaintainX's AI features with ours. Take the insight, not the method: a fixed rule computes, AI only explains with sources, a person confirms, read-only toward plant systems.

Own: `packages/rules/src/rules/what_changed.py` (new) + tests, `services/api/src/api/routes/what_changed.py` (new), `apps/web/features/what-changed/**` (new), tests under your own names. No migration.

- **What changed**: compare this week with the previous 4 weeks per line: downtime minutes, MTTR, repeat stops, stops per machine and per fault (brief 140's definitions). A change counts only if it passes a fixed threshold (at least 3 stops and 30% or 60 minutes).
- **Why, from records**: for each change, link the likely drivers by rules: a fault code that rose on one machine; a PLC change on that machine within 7 days before the rise (brief 97); a part swapped; a new product or shift pattern if the data has it. Each driver is a record with a date, never a guess; "No driver found in the records" when none.
- **Card**: "Downtime up 38% (212 to 293 min): filler E-101 tripled after a PLC change on Dec 3 (rung 14, by J. Diaz)." on the cockpit (export the component; placement is an Integration note) and as a brief 154 adapter.
- AI may phrase the card from the computed changes and drivers only. Tests for thresholds, each driver rule, and no driver.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
