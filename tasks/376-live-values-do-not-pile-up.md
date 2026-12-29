# 376 Live values do not pile up

We tell plants that raw readings go after 30 days "however they arrived". That holds for `process_sample`'s successors (`store/timeseries`), not for `connection_signal`, where every value of a live connection is kept for ever. Two problems: the promise is not true, and the disk fills. This is the most important brief of the round.

1. Measure first, in the PR: bytes per value in `connection_signal` with its three indexes, and what 60 machines at the rate of `docs/connect/collector.md` write in a day, a month, a year.
2. Values older than the company's own raw setting go, with the existing daily job and setting; no second setting. The job never holds a long lock, never slows uploads or pages (measure with the load suite), can stop half way, and one company's failure does not stop another's.
3. Nothing that is still needed goes: stops, counts and KPIs already worked out stay exactly the same, to the row, after the removal. A running stop that began before the line keeps its start. The last value of every address stays (it is the machine's state now).
4. A rebuild, a corrected clock, a changed map or a late backlog that reaches past what is still kept must not erase or change what was worked out from values that are gone. It stops at the oldest kept value and says so. Find every caller of `_rebuild` and of `connection_signal` and list them in the PR.
5. A page that shows the values behind a number says "the raw values were removed on <date>, your setting is N days" instead of an empty table. "Test on one machine" keeps its result (0374); a run nobody opened is settled by the job before its values go.
6. Day partitions if the measurement says row deletes cannot keep up. Then the migration must work on a table that is already large and in use, without a long lock; say how it was tested.
7. `GET /admin/health` turns red when the oldest live value is more than 26 hours past the setting, as for the others.
8. Take the "not yet covered" notes out of `docs/pilot/security-overview.md`, `docs/security/data-lifecycle.md` and the retention card, only once a test proves the statement.

Owns: `store/connections.py` (reads and removal), `store/timeseries/retention.py`, the job, the retention card, those docs. Migration number 0376.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
