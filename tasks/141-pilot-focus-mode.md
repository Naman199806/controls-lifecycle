# 141 Pilot focus: one line, one problem, five things on screen

Why (goal doc, blocker 4): a plant manager in a pilot opens Racklore and sees about 30 menu items (spares, sourcing, CAD fixtures, migration center, roadmaps...). The problem we sell is one: stops on one line get fixed faster and come back less. The first screens must show only that.

Own: `apps/web/features/focus/**` (new), `apps/web/app/settings/focus/**` (new), `services/api/src/api/routes/focus.py` (new), `packages/store/src/store/focus.py` (new), `db/migrations/0064_focus_mode.sql` (new), tests under your own names.

- **A tenant setting "Pilot focus"**, on by default for new tenants in a pilot (brief 116 pilot plan exists), switchable by an admin. Stored per tenant (migration 0064, RLS like the other tenant tables).
- **With focus on, the sidebar shows five items**: Home (the line cockpit), Stops (incidents and troubleshooting), Line main (brief 121), Results (the impact from brief 140 against the baseline, or the current pilot results if 140 is not merged), and Review. Everything else sits under one "More" item. Export the item list from `features/focus`; the nav change itself is an Integration note (shell is shared).
- **Home in focus mode** leads with the one number (downtime minutes this week vs the baseline week, MTTR, repeat stops), then today's open stops, then "what to fix first".
- Hidden pages still work by URL; nothing is removed or disabled.
- A short "Why only five?" note in settings explains the pilot focus and how to turn it off.
- Tests: setting on and off, the item list, nothing hidden is broken by URL, a persona test for the line owner and the tech.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
