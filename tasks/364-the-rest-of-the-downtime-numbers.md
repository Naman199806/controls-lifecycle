# 364 The rest of the downtime numbers

357 gave the main screens one rule. Its pull request (#441) lists the places that still count by themselves. Two matter in a pilot: the pilot's own pages, and the moment a plant's stop log starts after its baseline was taken from work orders.

1. Move to `rules.downtime`: pilot command, pilot ready, pilot week, go-live and admin pilot health, machine pages, the line health PDF's table and back-up time. Numbers added up in the browser move to the server.
2. The comparison test in `tests/e2e/test_zz_one_downtime_number.py` reads these too.
3. Baseline from work orders, this week from the stop log: the overview now says "not compared". When work orders cover both windows, also show that like-for-like figure, named as such: "By work orders alone: 90 minutes, down from 140." The stop log stays the headline. Never convert, never mix.
4. Loss tree, stop reasons, causes and areas stay views of the stop log. Each says so, and their total equals the stop log's total for the window. When the line's downtime comes from work orders, they say why they are empty.
5. `GET /v1/stops` and exports carry the source of each row, so a customer adding them up gets our number. Say in the API reference how.
6. One definition of time to repair everywhere, or a different name where it means something else.

Owns: the pages and routes in 1, 4 and 5 and the like-for-like line. Not the handover (359), not the signals route (363).

390, 768 and 1440 pictures, before and after. Done means: tests first, an e2e, tenants stay apart, English and Spanish where words change, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
