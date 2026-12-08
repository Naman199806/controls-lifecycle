# 105 Migration center: move any company from its current tools to Racklore, safely

Why: every plant already has a CMMS, spreadsheets, an MES or historian, and PLC projects. Switching must feel safe: read-only, run in parallel, nothing lost, and each source has a clear, repeatable path. This turns our many importers into one guided product and a written plan we can hand to a customer.

This brief OWNS: `apps/web/app/migrate/**` (new), `apps/web/features/migration/**` (new), `packages/parser/src/parser/migration/**` (new: source profiles and field-mapping templates) + tests, `packages/store/src/store/migrations_plan.py` (new) + tests, `db/migrations/0038_migration_center.sql` (tenant tables, RLS: migration_project (source system, scope = plant/line, phase), migration_step (kind, status, counts, report JSON), mapping_template (per source, saved per tenant)), `services/api/src/api/routes/migration.py` (new) + tests, `services/collector/src/collector/sql/**` (new: read-only SQL source for plants whose data lives in SQL Server/Postgres/MySQL behind Power BI; SELECT-only, allow-listed queries, no writes; tests with SQLite), `docs/migration/**` (new: playbook + one page per source), `tests/e2e/test_migration_center.py`, `docs/screenshots/105/**`. Reuse existing importers (asset register, work orders, MES/downtime, process data, CMMS sync, PLC/robot/HMI parsers, manuals); call them, do not change them.

## Product: /migrate
1. **Pick sources** (cards): CMMS (Maximo, SAP PM, Fiix, MaintainX, UpKeep, Limble, eMaint, Infor EAM), spreadsheets/Access, SQL database (Power BI-style), MES (Ignition, FactoryTalk, AVEVA/Wonderware, Plex, generic export), historian (PI, Canary, generic CSV), PLC/robot/HMI projects, manuals folder. Each card says what we take, how (file export, read-only API, read-only SQL), and what we never do (write back).
2. **Scope**: start with one line (line-first) or a plant.
3. **Map**: auto-detect columns with the source profile; show the mapping template; user fixes and saves it per tenant (reused next time and for other lines).
4. **Dry run**: preview counts, duplicates (by external id/name/serial), unmatched machines, rejected rows with reasons; nothing written yet.
5. **Import**: writes through the existing importers; new assets/parts go to the review queue as today; a step report is kept.
6. **Parallel run**: the old system stays the system of record; scheduled re-sync (CMMS API or repeated file drop) keeps us current; a reconciliation view shows differences (counts, recent work orders missing).
7. **Cut-over checklist** (optional, the customer decides): which workflows move first (troubleshooting, incidents, shift report), what stays in the CMMS (work order execution can stay there), sign-off. Nothing is deleted or written back in any phase.
- Progress page per project: phase, steps done, data counts per entity, open issues.

## Docs: `docs/migration/`
- `playbook.md`: phases (discover → line pilot → parallel run → expand lines → optional cut-over), timeline per phase (typical: 1 line in 1-2 weeks), roles (plant IT, maintenance lead, line owner, us), data security (read-only, where data is stored, deletion), rollback (we never write to their systems, so stopping is just stopping).
- One page per source: export steps (menu paths written as "typical; verify on your version"), required fields, field mapping table, known pitfalls, API option if any.

## Done means
Parser tests for each source profile with synthetic files; SQL source tests (SQLite, rejects non-SELECT, rejects non-allow-listed queries); store/API tests incl. RLS; e2e: create a project for a CMMS export + an MES CSV for one line → dry run → import → parallel re-sync shows reconciliation. Screenshots. Lint/test/build/check:api. PR, report under 200 words.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file brief 105 owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
