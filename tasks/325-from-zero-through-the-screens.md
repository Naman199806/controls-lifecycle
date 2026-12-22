# 325 From zero, through the screens

`tests/e2e/test_from_zero.py` proves every file kind through the API. Nothing proves that a person can do it by clicking. That is what a pilot's first day is.

1. One browser journey on the real stack (web, API, worker, Postgres), starting from an empty company: sign in, create the plant and Line 3, upload every sample file from `scripts/sample_plant/` through its own screen, confirm what was read, draw the line from the floor plan, publish it, open a machine card, log a stop and its fix, and open the shift handover and the pilot report.
2. Compare what the screens show with `truth.json`: counts, names and one number from each file kind.
3. Run it as a production admin on a desktop, then the floor part as an operator on a phone size. The operator must see the trimmed card.
4. Count clicks and seconds per step and write them to `docs/pilot/first-day.md`, along with every place where the next step was not obvious. Fix the small ones here; list the others.
5. Any bug found: write the failing test, then fix it, even outside the owned paths. List each one in the PR.

Owns: the new journey under the stack specs, `docs/pilot/first-day.md`, and the fixes. Label all data as sample.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
