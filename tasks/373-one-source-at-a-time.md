# 373 One source at a time

A line can have both: a live connection and the plant's own export of the same days. Brief 369 found that the export check (161) reads live and imported stops and counts together. Counted twice, a shift has double downtime and double parts, and nobody can see why.

1. First show it: tests on real Postgres with one day in both sources, for every place that reads `downtime_event` or `production_run`: KPI page, home, line page, weekly review, pilot baseline and report, exports, assistant, value and impact pages. List in the PR which ones count twice today.
2. One fixed rule, in one place, used by all of them: for a line and a stretch of time one source counts. Live where it was read; the export where it was not. Never both, never an average. Repairs from the maintenance system are another kind of record and stay as they are (`rules/downtime.py`, `choose`).
3. The page says which source its number comes from, and where it changes inside the period shown.
4. A person allowed to change the line's settings can choose the export for a stretch (name and reason kept, can be undone).
5. The export check compares the export with itself only. Live against theirs stays in brief 369's view.
6. A pilot's "before" number must not move when the live connection starts.
7. Tests: overlap of a whole day, of half a shift, an export that arrives later, a gap in the live data filled by the export, clock change night.

Owns: the choice of source in `packages/rules` and `packages/store`, and its use in the readers above. Start after 372 if both change `store/connections.py`; otherwise side by side. Migration number 0373.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green (do not wait for `week (7)`). Report under 200 words.
