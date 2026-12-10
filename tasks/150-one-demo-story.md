# 150 One demo story: the same plant and the same numbers everywhere

Why (investor and plant calls): the demo, the tour, the use cases (133), the ROI calculator (134), the case study example (136) and the rehearsal plant (139) each use their own sample data. A sharp viewer notices that the line on Home and the line in the case study do not add up. The demo must tell one story whose numbers reconcile.

Own: `apps/web/lib/mock/**` and `apps/web/lib/mock.ts`, `apps/web/features/use-cases/**` (data only), `data/rehearsal/**` (shared with 139: extend, do not break its tests), `scripts/seed_demo.py`, `docs/demo-story.md` (new), tests under your own names.

- **One synthetic plant** (the brief 139 plant, Lakeside Bottling, Line 2, invented), one 60-day history, one cast of people and machines, used by the mock web app, the tour, the use cases, the case study example and the seeded demo database.
- **The story** in `docs/demo-story.md`: baseline 30 days, pilot 30 days, the five use cases as dated events in that history, and the resulting MTTR, repeat stops and minutes recovered computed by brief 140's rule (or by the hand calculation in the 139 runbook if 140 is not merged).
- **A consistency test** that loads the mock data and asserts the same numbers wherever they appear (Home, Results, case study example, tour steps, use-case pages).
- Every page in the demo keeps its "Sample data" label. No real company names or logos.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
