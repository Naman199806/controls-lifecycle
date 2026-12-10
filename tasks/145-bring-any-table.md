# 145 Bring any table: stop logs from SQL, Excel or a homegrown dashboard

Why (Naman, Dec 10): many plants do not keep stops in a CMMS. They keep them in an Excel sheet, a SQL Server table behind an in-house dashboard, an MES export or a historian report. Brief 118 imports messy CMMS work-order exports as they are; stop logs and other tables in arbitrary shapes are not covered, so those plants cannot start a pilot. During a pilot we never connect to their database (that starts the IT review we avoid); they give us an export or a saved query result.

Own: `packages/parser/src/parser/tables/**` (new), `packages/rules/src/rules/table_mapping.py` (new), `packages/ai/src/ai/features/table_mapping/**` (new), `services/api/src/api/routes/table_import.py` (new), `packages/store/src/store/table_mappings.py` (new), `db/migrations/0066_table_mappings.sql` (new), `apps/web/features/table-import/**` (new), `apps/web/app/add-data/table/**` (new), `docs/integrations/any-table.md` (new), tests under your own names.

- **Accept** CSV, TSV, Excel (.xlsx, several sheets), and a SQL query result saved as CSV or pasted as text, up to the existing upload limits. Read with the existing safe parsers; never execute anything from a file.
- **Targets**: stop / downtime events (start, end or duration, machine, fault code or reason, notes, shift), work orders, and production counts (good/bad parts per interval). One upload can map to one target.
- **Mapping**: deterministic rules first (header names in several languages, value shapes such as timestamps, durations "1:30" / "90 min" / "1.5 h", machine names that match the line). The AI proposes only for columns the rules could not place, with its reason; a person confirms every column in a preview showing the first 20 rows as they will be stored. Unknown columns are kept as notes, never dropped silently.
- **Saved mappings** per line and source name (migration 0066, RLS like other tenant tables), so next week's export of the same shape imports with no questions; a changed header asks again.
- **Messy data handled and counted, never hidden**: mixed date formats (with the plant's locale), merged header rows, totals rows, blank lines, duplicate rows, events with no end. The import summary lists what was skipped and why.
- Stops imported this way feed the same records the pilot uses (incidents and stop history), so brief 140's impact rule and the pilot report work on them.
- Synthetic fixtures: an Excel downtime sheet with merged headers, a SQL Server-style export, an MES report with totals rows, a Spanish-header sheet.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Read `docs/goal-q1-2027.md` first: every change must serve the goal there. Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
