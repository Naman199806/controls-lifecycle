# 181 One table that behaves the same everywhere

Why: lists of machines, parts, stops, work orders and review items each sort, filter and page differently. Users learn one and are lost in the next.

Own: a new `components/ui/data-table/**` (built on what the app already uses for tables), and the adoption in these lists only: machines (`/machines`), spares/parts, stops on the line page, review queue. Work orders are brief 179's: leave them. Browser specs under your own names.

1. One DataTable: sort by any column, a filter box plus per-column filters, sticky header, column chooser, compact/comfortable density, CSV export of what is shown, keyboard row navigation, row click opens the record.
2. Remembers sort, filters and columns per table per user (local preference).
3. Empty, loading and error states built in; counts ("24 of 312 machines").
4. Phone: rows become cards with the 3 most important columns; no horizontal scroll.
5. Numbers right-aligned with units in headers; dates in one format.
6. Tests first: unit tests for sort/filter/export; one browser spec per adopted list (sort, filter, export, phone cards).

Done means: web tests, tsc, lint, your specs and the specs of the pages you adopted pass (`--workers=1`). Normal PR. Report under 200 words.
