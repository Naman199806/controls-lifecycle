# 291 We know before the plant does

Why: in a live pilot, if the collector stops or the API errors, we must find out before the plant manager calls. Today nothing pages us.

Own: `services/api/src/api/core/telemetry*.py`, `services/collector/src/collector/heartbeat*.py`, `apps/web/features/ops-status/**`, `docs/runbooks/on-call.md`.

1. **Heartbeats:** each edge collector sends a heartbeat every 60 s (version, buffer depth, last tag time, clock offset). A site silent for 5 min, a buffer over 50% or a clock off by over 2 s raises an ops alert.
2. **Errors and SLOs:** structured error counts per route; SLOs of 99.5% API availability and p95 under 500 ms over 7 days, with burn-rate alerts. A sink is pluggable (log, webhook); credentials come from env only.
3. **Our ops page** (`/admin/ops`, Racklore staff only): every site's collector health, data freshness, error budget left. A public status page per tenant shows only up, degraded or down.
4. **On-call runbook:** what each alert means and the first 3 checks, all read-only toward the plant.
5. **Test:** unit tests on alert rules (a site going quiet, clock drift, a burning budget), and an e2e scenario that stops plantsim and sees the alert.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
