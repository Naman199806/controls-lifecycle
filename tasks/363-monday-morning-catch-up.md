# 363 Monday morning catch-up

362 lets a collector keep a week of values for 60 machines: about 76 million values in 15,268 batches. Sending them took 17 minutes against a stand-in in memory. Nobody has measured the real server: every second it spends on a batch adds about 4 hours. If it takes two days, the plant's Monday numbers are wrong until Wednesday.

1. Measure first, on GitHub, with the real API and Postgres: one batch, a day, a week, for 14 and 60 machines. Where does the time go (insert, duplicates, rebuild, commit)? Put the table in the PR.
2. Goal: a week for 60 machines caught up within 4 hours on the smallest server size in `docs/pilot`, while live values keep arriving within 10 seconds and the pages stay inside their budgets.
3. Fix the slowest part first and measure again. Never trade a correct count for speed: the caught-up line must hold exactly the stops, minutes and counts of the same week sent without an outage. The rehearsal checks it.
4. While it catches up, the line, the KPI page and the handover say so in one line: "Catching up: values up to Saturday 14:00 are in. About 2 hours left." The time comes from the measured rate; no rate yet: no time.
5. A machine whose state changed during the outage and not since shows "not known yet" until its value arrives, never the old state as if it were current.
6. Several collectors that come back at the same time share the server fairly; one plant's backlog never slows another tenant.
7. An alert or incident for something that ended during the outage is recorded with its real times and does not page anyone on Monday.

Owns: the signals route and its store functions, the catch-up line, the live state's "not known yet". Not the handover's sections (359) and not `rules.downtime`. Migration 0364 if needed.

Done means: tests first, an e2e, tenants stay apart, English and Spanish where words change, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
