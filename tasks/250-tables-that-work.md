# 250 Tables that work like a tool

Why: `components/ui/data-table` exists, but only 5 features use it, while 22 hand-roll `<table>`. Lists of tickets, machines, parts, people, projects, stops and rounds each sort, filter and page differently, and some can't do it at all.

Own: `components/ui/data-table/**` (extend), and the migration of list pages to it. List each file in the PR. 237's ticket views and keyboard shortcuts must keep working: build them on top of this table, not beside it.

1. **One table** with:
   - sort, multi-filter chips, a free-text search, column chooser and reorder;
   - sticky header and first column;
   - row selection with a bulk-action bar (237's pattern), keyboard (`j`/`k`, `x`, Enter opens), row actions menu;
   - empty and loading states (239), and density from 248;
   - virtualised rows so 5,000 rows scroll smoothly;
   - export to CSV of exactly what's shown;
   - saved views (237's API) where the page has them.
2. **Numbers** right-aligned in tabular figures, through 236's MetricValue where they're KPIs. Status cells use 248's status colours with a word, never colour alone.
3. **Phone:** below 640 px, rows become cards with the 3 most important fields and an expand control. No sideways scrolling of the whole page.
4. **Migrate** tickets list, machines, parts and spares, people and org list, projects table, stops, rounds history, alerts, connections and the audit trail. Delete the hand-rolled tables.
5. **Accessibility:** proper table semantics, `aria-sort`, and announced filter results.
6. **Tests:** sort and filter logic, CSV matching the view, virtualised scrolling at 5,000 rows, the phone card layout, and keyboard paths.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
