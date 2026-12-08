# 99 Obsolescence and capex roadmap (per line, roll-up to plant)

Why: the deliverable a VP of operations or CFO buys: "migrate these controllers over three years for this much, risk drops this much", built from cited lifecycle data and the line's own downtime.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/rules/src/rules/roadmap.py` (new: group parts into migration packages (same controller family/rack), cost from catalog prices or entered estimates, risk score before/after from rules.risk, budget-constrained ordering by risk reduction per dollar, year buckets) + tests, `packages/store/src/store/roadmaps.py` (new) + tests, `db/migrations/0033_roadmaps.sql` (tenant tables, RLS: roadmap, roadmap_package, scenario, approvals), `services/api/src/api/routes/roadmaps.py` (new) + tests, `apps/web/app/lines/[id]/roadmap/**`, `apps/web/app/plants/[id]/roadmap/**` (roll-up only), `apps/web/features/roadmap/**` (new), `tests/e2e/test_roadmap.py`, `docs/screenshots/99/**`.

- **Packages**: auto-grouped (e.g. "Line 3 ControlLogix L61 → L83E rack"), each with parts, successors (rule verdicts), estimated cost range, downtime needed to cut over, risk now vs after, and linked incidents/downtime that the package would prevent.
- **Scenarios**: yearly budget caps and must-do items; the planner orders packages by risk reduction per dollar; compare scenarios side by side. All money from rules and entered numbers, never AI.
- **Board-ready output**: a one-page PDF and XLSX per line and a plant roll-up: chart of risk over years, spend by year, top packages, assumptions listed.
- AI writes the executive summary paragraph only, citing the numbers.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
