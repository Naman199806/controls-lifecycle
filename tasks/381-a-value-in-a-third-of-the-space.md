# 381 A value in a third of the space

376 measured 338 bytes for one live value, more than half of it indexes: 3.5 GB a day for 60 machines, about 105 GB held at 30 days. That is what the first plant's database bill and every backup and restore will be made of.

1. Measure what each index of `connection_signal` is used for (every query that reads the table, with its plan) and what a value really needs. Say in the PR which index or column can go.
2. A value that did not change is not stored again and again: keep when it changed and until when it was last read the same. Check every reader first: source clock (366), data health, arrival times (374), stale tags and "read until" (368) all use the times of values. None may change its answer.
3. Aim: at most a third of the space for the plant of `docs/connect/collector.md`, uploads not slower, pages not slower (load suite). If a third cannot be reached without changing an answer, reach less and say so.
4. The change is made on a table that is large and in use: no long lock, in steps, can be stopped and gone on with, old and new readable side by side for one release.
5. The property test of 379, if merged, and the week run (`week (1)`) show identical stops and counts, row for row.
6. `docs/runbooks/capacity.md`: disk, memory, backup size and restore time for 10, 60 and 200 machines, measured or worked out from the measurement, marked which.

Owns: `store/connections.py` (writing and reading values), the retention job's deletes, capacity docs. Migration number 0381.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
