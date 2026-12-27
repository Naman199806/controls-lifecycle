# 357 One downtime number

A line's overview counts downtime from work orders. The card under it, the stops page and the KPI page count it from the stop log. In 346's sample line one page says "250 minutes lost" and, a few rows lower, "10 h 09 min downtime" for the same machines and week. A plant manager who sees that stops trusting every number.

1. List every screen, report, alert, TV, export and API read that shows downtime, stops or time to repair: which rows it reads, which window, which stops it leaves out. Put the table in the PR.
2. One fixed rule picks the source for a line and a window: the stop log when it covers the window, work orders when there is no stop log. Write down what "covers" means. A window with both is never added up, and never mixed without saying so.
3. Every screen in 1 uses that rule through one function in `packages/rules` and one read in the store. Same line, same window, same number everywhere; a test reads them all and compares.
4. The number says its source in a few words. If the other source has a different total, one line says so with the difference and a link to the stops that are in only one of them.
5. A pilot's baseline and its results must use the same source. If the source changed in between, say it on the result; do not convert.
6. Published reports keep the numbers they were signed with.

7. From the rehearsal: "downtime" is machine minutes added up on the KPI page and the handover, but time with any machine stopped on the weekly review. Pick one meaning for the word, give the other its own name, and use both names the same way everywhere.
8. Also from the rehearsal: the KPI page says "from the line's MES exports" and warns about the stop log's coverage when its numbers are live. Say the real source.

Starts after 358: both change the handover and the weekly review.

Owns: the source rule, its store read, and the number (not the layout) on the pages in 1. Not `features/line-3d` (342).

Measure: a year of stops on 60 machines stays inside the budgets of the perf tests. Migration 0362 only if an index is needed.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures, English and Spanish, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
