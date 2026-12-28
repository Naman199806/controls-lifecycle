# 372 Catching up with room to spare

A week offline for 60 machines caught up in 3.31 h and in 3.65 h on two runs of `tests/rehearsal/catch_up_week.py`; the promise is 4 h. Live values meanwhile came 14 and 15 s late (95 of 100), where 10 s is wanted. That is too close and too slow. Same small server; no bigger one.

1. Measure first: where the time of one backlog upload goes (reading the request, storing, working out the hour, answering) on the CI runner, as a table in the PR. Then change what costs most. Keep a change only if the measurement shows it.
2. Goal: a week in 2.5 h or less in three runs in a row, live values within 10 s for 95 of 100, the other company's live values not slower than today, memory not above today's.
3. Live values go first: a backlog upload never holds up a live one of the same or another line for longer than one batch.
4. The result stays the same to the last stop and part. Compare with the current code on the generated days of brief 368 and on the week.
5. The remaining time shown to people was off by 19 of 100 at the median. Bring it under 10, or say "about".
6. The weekly run keeps its numbers, so a slow drift is seen. It fails above 3 h, not at 4.

Owns: the upload path in `routes/connections.py` and `store/connections.py`, `api/catch_up.py`, `store/catch_up.py`, the collector's uplink, `tests/rehearsal/catch_up*`, `catch-up.yml`. The rules for stops and counts do not change. Migration number 0372.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green (do not wait for `week (7)`). Report under 200 words.
