# 379 Every part is counted once

While combining 376 we found parts missing: a count read exactly on the hour belongs to the hour before, and when a returning plant PC's batch began with it, that hour was never built again (fixed in `_rebuild`, test in `tests/e2e/test_zz_live_retention.py`). Nobody had looked for this kind of fault; there may be more. The first plant will compare our number with the counter on the machine. It has to match.

1. A property test (Hypothesis, on real Postgres) through the API: one plant's true history (counter, stops, resets, a counter that rolls over) is sent in any batches, on time or late, twice, out of order, beside a backlog, with the job of 376 running between uploads. Whatever the order, the finished hours hold the same stops and the same parts as the same history sent in one piece, and the parts add up to the counter's difference.
2. Times are drawn on purpose where faults live: exactly on the hour, on a shift change, on a day change, on a clock change (summer time), on the removal line, one microsecond either side; two values with the same time.
3. The same for a connection with a corrected clock, for two connections on one line, and for a line that also has an export (373).
4. Each fault found is fixed at its cause, with the smallest example the test gives kept as its own test. List them in the PR in plain words: what a plant would have seen.
5. A "does it add up" check on the KPI check page for one machine and one shift: the counter at the start and the end as read, the difference, our parts, and why they differ if they do (reset, time not read). It never changes a number.
6. The test runs in CI within 5 minutes with a fixed seed, and nightly with a new seed and more examples.

Owns: `routes/connections.py` (`_rebuild`, `_upload`), `api/catch_up.py`, `rules/signals.py`, the check on the KPI check page.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
