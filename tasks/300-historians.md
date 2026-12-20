# 300 Read the plant's historian

Why: many plants already keep years of machine data in a historian (AVEVA PI, Canary, Ignition historian, InfluxDB). Reading it gives Racklore months of history on day one, and lives where IT already allows access.

Own: `services/collector/src/collector/sources/historian/**`, `services/plantsim/src/plantsim/servers/historian*`, `docs/integrations/historian.md`.

1. **Read-only connectors:** PI Web API (REST), Canary Views API, Ignition tag history (via its gateway API or the SQL tables), InfluxDB (v2 query API). Credentials from the collector's secret store only; every connector refuses write endpoints and a test proves it.
2. **Backfill:** pull a chosen date range for mapped tags in pages, resumable, rate-limited, through the same edge buffer (283) and ingest guards (292), so history and live data go into the same partitions (293) without duplicates.
3. **Mapping:** reuse tag suggestions (281) on historian tag names and metadata.
4. **Simulated historians in plantsim** for PI Web API and InfluxDB with 90 days of a sample line, and e2e tests: backfill 90 days, then the weekly review and OEE trend show the history.
5. **Docs:** what IT needs to grant (a read-only historian account, one URL), in the trust-pack style.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md` when you change what a folder reads or writes. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
