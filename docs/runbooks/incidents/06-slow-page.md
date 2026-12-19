# Incident 06: a page is slow

Game-day scenario: `slow_page`

## Symptom
"The trends page takes forever." `/admin/health` shows a Slowest page with p95 over 1.5 s (flagged "slow"), or the plant says it is slow.

## Detect
- `/admin/health`, Slowest page column (per tenant, p95 of the last 50 samples per page; browser timings and API routes).
- `/metrics`: `histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket[5m])))`.

## Checks
1. API route slow or only the browser? If the API p95 for the matching route is low, the page is slow in the browser (large data, many requests).
2. Is it one tenant or all? One tenant with a year of data points at a missing limit or index (`docs/perf.md`); all points at the platform (load, database, cold start).
3. Is the host asleep or restarting? A free-tier host takes a while to wake after idle.
4. Any deploy in the last hour? Compare with the time the p95 moved.

## Fixes
1. Missing pagination or window: narrow the default date range for the page and open an issue to fix the query.
2. Platform load: scale the API replicas or the database; see `capacity.md`.
3. Cold start: keep one instance warm.
4. After the fix, confirm the p95 on `/admin/health` falls under 1.5 s on the next samples.

## Escalate
p95 over 5 s for several plants at once: treat as incident 08.
