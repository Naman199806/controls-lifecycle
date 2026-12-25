# 344 Fix it from the map

Starts after 339 and 343. The map shows who needs help. Now the person fixes it from there. First list what tickets, stop reasons, fault fixes and spares already do and join those: no second way to do the same thing.

1. A stopped machine's card, in this order: what is wrong and since when; what fixed it last time (from closed tickets and confirmed stop reasons, with how often and when, newest first); the part it needed and whether it is in stock and where; what to do first, only from an approved source, with the source named.
2. "I'm on it": one tap, seen by everyone on the map and the floor TV with the name and time, released by the person, by a lead, or when the machine runs again for 5 minutes. It says who is helping. It is never used to rate or rank anyone, and no report counts it.
3. Close it with the cause: suggested from the signals and earlier causes, chosen by the person, a note by voice or typing, the part used. It becomes the fix the next person sees.
4. No earlier fix: say so plainly and offer "Ask" (the right role by the routing rules) and the manual's page for the fault.
5. Read-only toward the plant and the CMMS: nothing restarts a machine or changes a stock count there.
6. Works with gloves on a phone, offline with the existing queue, in both languages, and by keyboard.

Tests: two people take the same stop at the same moment; the machine restarts while someone types; offline and back; an e2e from a plantsim fault to the fix shown on the next stop.

Owns: the machine card in `features/line-map` and its joins, the "on it" record with its routes, tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
