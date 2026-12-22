# 322 Old readings really go

Brief 320's midnight run found it: a tag reading older than the raw retention that lands in `tag_reading_default` (no daily partition for its day) is never removed by `ts_apply_retention` for a company on the longest raw setting. We promise plants a retention period, so this must be true for every row.

1. Reproduce it first with a failing store test: late readings, a backfill from a historian export, a collector that was offline for weeks.
2. A migration that makes retention cover the default partition per company, in batches so a large plant does not lock the table. Hourly and daily roll-ups must still be built before the raw rows go.
3. A check on `/admin/health`: oldest raw reading per company against its setting, and rows sitting in the default partition. It turns red when retention is behind.
4. A property test: random reading times, settings and run times; after retention runs, nothing older than the setting is left and nothing newer is lost.
5. Update the retention line in `docs/pilot/security-overview.md` to what is now true.

Owns: the migration, `packages/store` time-series retention, the health check and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
