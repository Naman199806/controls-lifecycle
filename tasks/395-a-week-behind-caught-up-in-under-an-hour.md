# 395 A week behind, caught up in under an hour

When a plant's connection has been away for a week, `tests/rehearsal/catch_up_week.py` (CI job `week (7)`) measures how long Racklore needs to work it all out. It was 0.76 to 1.17 h on December 30; after 383 and the counting fixes of December 31 it is 1.64 to 1.68 h. The limit is 2.5 h. Part of that is the CI machine: one of those runs was 37 % slower at everything. Find out how much is ours, and take it back before the first plant.

1. **A number that does not depend on the machine.** The rehearsal also counts, per batch of an hour: queries, rows read, rows written, and rows written that were the same as before. It prints them next to the hours. The job fails when queries or rows a batch grow by more than 15 % over a baseline in the repo.
2. **Say where the time goes**: the ten most expensive statements (`pg_stat_statements`, or `EXPLAIN (ANALYZE, BUFFERS)` on the slowest), and the share of the rules in Python. Put the table in the PR, before and after.
3. **Take out what is done twice.** Likely places, to be confirmed by point 2 and not assumed: stretches not read and shift windows read again for every step of the same connection; hours written again unchanged; a separate query for each counter address in `next_values_at` and `values_at`; `_before_the_gap` and `held_stop` asked per machine.
4. Live values keep coming first while it catches up. Their 95th percentile was 9.3 s in that run; aim for under 5 s, and make the job fail above 15 s.
5. No number may change. `tests/property/test_counted_once.py` passes with 300 examples on three seeds that were not used before (`gh workflow run counted-once.yml -f seed=...`); give the run links.

Aim: under 1 h on a machine where the old code takes 1.17 h, shown by running both on the same machine. If it cannot be reached without giving up something in points 4 or 5, stop at what can and say so.

Owns: `packages/store/src/store/connections.py`, `services/api/src/api/routes/connections.py`, `packages/rules/src/rules/signals.py`, `tests/rehearsal/catch_up_week.py`. An index is migration 0385, created so that a running plant is not blocked.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
