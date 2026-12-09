# 124 Engineering projects: short and long-term line projects, with the KPI result proven from data

Why: line owners and engineers run projects all year: a fixture change this week, a retrofit next year. Today they live in spreadsheets and nobody checks whether OEE actually moved. Racklore should run the project and prove the result.

This brief OWNS: `db/migrations/0054_projects.sql` (tenant tables with RLS: project (line, title, kind: quick fix | improvement | retrofit | capex | npi, owner, sponsor, status: idea | planned | in progress | done | dropped, start, due, budget, actual cost, target KPI + baseline + target value, linked machines, linked improvement or roadmap item), project_milestone, project_update), `packages/store/src/store/projects.py` + tests, `packages/rules/src/rules/project_impact.py` (deterministic before/after comparison with a minimum data window and a confidence label) + tests, `services/api/src/api/routes/projects.py` + tests, `apps/web/app/lines/[id]/projects/**`, `apps/web/features/projects/**`, `tests/e2e/test_projects.py`, `tests/browser/specs/projects.spec.ts`, `docs/screenshots/124/**`.

## What it does
- Project list per line and a plant roll-up: status, owner, due date, budget vs actual, target KPI.
- A simple timeline (milestones on a line per project; keyboard and screen-reader friendly).
- Link a project to existing improvement proposals (brief 78), roadmap items (brief 99) and workspace drafts (brief 121): no copies.
- **Result check**: when a project is marked done, `rules.project_impact` compares the target KPI before and after (same shift pattern, minimum 10 production days each side, excludes planned downtime) and labels it: improved, no change, worse, or not enough data. The number shows its data window and source.
- Payback: actual cost vs dollar value of the measured change, using the line's downtime cost setting.
- AI may draft a project summary or next steps; a person saves them.

## Done means (specific)
Rules tests for impact (enough and not enough data, noise, planned downtime excluded). RLS tests. e2e: create a project linked to an improvement → mark done with seeded before/after KPI data → result "improved, +3.1 OEE points" with its window → payback shown.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
