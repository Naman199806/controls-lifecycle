# 274 Fast under load

Why: a plant with 40 lines, a year of stops and 200 people must feel as fast as the demo.

Own: new `tests/perf/**` (load seed and measurements), plus fixes in API routes, store queries and pages.

1. **Load seed:** a synthetic plant with 40 lines, 400 machines, 200k stops, 20k tickets and 200 people, created by a script in under 5 minutes.
2. **Measure:** API p95 for the 30 most-used routes; flag N+1 queries (count queries per request) and missing indexes (EXPLAIN on the slowest 10). Page timing for the 10 slowest pages on that seed.
3. **Fix:** add indexes, batch queries, paginate, and cache where a fixed rule allows. Targets: API p95 under 300 ms and pages interactive in under 2 s on CI hardware.
4. **Gate:** a CI job runs the measurements on a smaller seed and fails on a 25% regression from the committed baseline.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
