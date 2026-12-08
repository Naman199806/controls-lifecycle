# 75 MES and downtime import + line KPI dashboard

Why: owning the line means knowing its uptime and biggest losses. Plants can export this data today without any live connection.

Own: `packages/parser/src/parser/mes/**` (new) + tests, `packages/rules/src/rules/kpi.py` (new, deterministic OEE) + tests, `packages/store/src/store/kpis.py` (new) + tests,
`db/migrations/0019_production_events.sql` (tenant tables, RLS: production runs/counts, downtime events with reason codes, scrap), `services/api/src/api/routes/kpis.py` (new) + tests,
`apps/web/app/lines/[id]/kpis/**` (new), `apps/web/features/kpis/**` (new), `apps/web/components/dashboard/**` (add a KPI tile), `tests/e2e/test_kpis.py`, `docs/screenshots/75/**`.

- **Import** CSV/XLSX exports: downtime log (start, end, machine/line, reason code, reason text, planned/unplanned), production counts (shift, line, good, scrap, ideal cycle time), with column mapping and format detection for generic MES exports. Bad rows reported. Match machines by name/external id.
- **OEE** in `rules.kpi`: availability, performance, quality and OEE per line/machine/shift/day, with the formula and inputs shown (no AI). Planned downtime excluded from availability, per the standard definition; document it.
- **Top losses**: Pareto of downtime minutes by reason and machine, MTBF/MTTR per machine, trend vs previous period. Link each top loss to the machine page and its lifecycle/spares risk.
- **Web**: line KPI page (OEE gauge-free: big numbers + trend chart + Pareto bar chart + table), dashboard tile "OEE this week" and "Top loss". Mock data for the demo line.
- Read-only: imports only, nothing written back to MES.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
