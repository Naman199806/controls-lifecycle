# 253 Finish the table migration

Why: 250 built the shared `DataTable` (`components/ui/data-table`) and moved tickets, connections, audit trail, machine parts and downtime onto it. The rest of the lists still hand-roll `<table>` and sort, filter and page differently.

Own: the list pages below and their tests. Use `DataTable` as it is. If it needs a new option, add it in a backwards-compatible way and list it under "Integration notes". Don't change what any API returns.

1. **Migrate these lists to DataTable** (sort, filter chips, search, column chooser, CSV of what's shown, phone cards under 640 px):
   - people and team (`features/tenants/team-view.tsx`, the org list view in `features/org/`);
   - alerts (`features/alerts/alerts-view.tsx` lists);
   - rounds history (`features/rounds/`);
   - projects table;
   - API keys (`features/api-keys/api-keys-view.tsx`), installed base (`features/installed-base/`), compliance evidence (`features/compliance/evidence-view.tsx`).
2. **Leave alone** tables that are really charts or matrices: the SQDC tiles, control chart, permissions matrix, skills matrix, FMEA/DOE worksheets, loss tree and the LOTO record. Say so in the PR.
3. **Saved views** on people, alerts and projects, using 237's API as tickets do.
4. **Numbers** through MetricValue where they're KPIs, with status shown as a word plus a 248 status colour.
5. **Delete** each hand-rolled table you replace. Keep every existing `data-testid` that specs use, or update those specs in the same PR.
6. **Tests:** a unit test per migrated list (sort, filter, CSV), and phone 390 cards for people and alerts in the browser spec `specs/tables-finish.spec.ts`.

Done means: tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), and your own specs with `--workers=1`. Open a normal PR. Keep your report under 200 words.
