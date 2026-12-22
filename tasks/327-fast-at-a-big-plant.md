# 327 Fast at a big plant

The nightly load run (40 lines, 400 machines, a year of stops) has failed several nights in a row. Pull requests use a tenth of that data, so they stay green. Agents and the architect called the weekly review "a noisy check"; it is not. Measured on Dec 22 (p95, target 300 ms):

| Route | p95 | Queries |
|---|---|---|
| `/lines/{id}/weekly-review` | 1157 ms | 13 |
| `/lines/{id}/what-changed` | 534 ms | 14 |
| cockpit | 522 ms | 56 |
| `/lines/{id}/kpis` over 7 days | 508 ms | 15 |

1. Reproduce at scale 1.0 and read the query plans. Say in the PR what was slow and why: a missing index, a query per item, rows loaded that the rule does not need, or Python work.
2. Bring all four under 300 ms at full scale. Prefer an index, one query in place of many, or the hourly and daily roll-ups we already store. A cache only if its answer can never be stale without saying so.
3. Same answers as before: compare old and new results on the seeded plant, field by field, as `tests/perf/test_load.py` already does for search.
4. Cap queries per request for the cockpit in a test, so it cannot grow back.
5. A pull request that touches these routes or their store functions runs the full scale, not a tenth.
6. When a nightly run fails on main, open or update one GitHub issue with the numbers, so it is not missed for three nights again. Cover chaos, load and flake hunt.
7. `tests/browser/journeys/new-admin.journey.spec.ts` failed 1 of 5 in the flake hunt. Find the cause and fix it.

Never raise a limit or add a retry to get green.

Owns: the store functions and routes behind the four rows, one migration for indexes, `tests/perf/`, the three nightly workflows and that journey.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
