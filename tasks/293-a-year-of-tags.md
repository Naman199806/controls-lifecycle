# 293 A year of tags, still fast

Why: 500 tags at 1 s is about 15 billion rows a year. Today live readings go into ordinary Postgres tables. Pilots will run for months; numbers must stay fast and storage bounded.

Own: `packages/store/src/store/timeseries/**`, `db/migrations` (new ones only), `tests/perf/timeseries/**`.

1. **Partition** raw readings by day (native Postgres partitioning; no new database). Create partitions ahead of time and drop by retention.
2. **Rollups:** per-minute and per-hour aggregates kept up to date as data lands; KPIs and charts read rollups and touch raw only for the last hour.
3. **Retention:** raw for 30 days, minute data for 13 months, hourly kept; per-tenant settings, shown on the IT trust page.
4. **Budget:** a perf test seeds 90 days of 500 tags (compressed seed) and holds p95 under 300 ms for shift OEE, a 30-day trend and the weekly review; runs in perf-load.
5. **Backfill** from the edge buffer (283) writes into the right partitions without duplicates.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
