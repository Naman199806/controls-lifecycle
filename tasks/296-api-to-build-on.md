# 296 An API other systems can build on

Why: Racklore has 950 REST paths with an OpenAPI contract and scoped API keys, but they are our app's internal API: unversioned, undocumented for outsiders, and nothing pushes events out. A plant's MES, BI tool or integrator needs a small, stable, documented surface and webhooks.

Own: `services/api/src/api/routes/v1/**`, `services/api/src/api/core/webhooks*.py`, `packages/store/src/store/webhooks.py` (+ one migration), `apps/web/features/developers/**`, `clients/python/**`, `docs/api/**`.

1. **Stable /v1:** a versioned, read-mostly subset over the existing store: plants, lines, machines (assets), stops, OEE by shift/day, work orders, alarms, handovers, KPIs. Cursor paging, ISO times in UTC, the same error codes. Changes only add fields; a contract test fails on any breaking change to v1.
2. **Assets in and out:** `GET/POST/PATCH /v1/assets` with external ids (so an ERP/CMMS id maps to our machine), bulk upsert idempotent on external id. Read-only toward plant systems still holds: we never write to a PLC, MES or CMMS.
3. **Outbound webhooks:** subscribe to events (stop.started, stop.ended, oee.shift_closed, alert.raised, work_order.changed, handover.signed). HMAC-signed payloads, retries with backoff, a delivery log, and replay. Secrets are shown once.
4. **Developers page** (admin): create scoped keys (existing /api-keys), webhook subscriptions, the v1 reference rendered from OpenAPI, and copy-paste examples.
5. **Python client** generated from the v1 contract, with a 10-line example (pull yesterday's OEE to CSV).
6. **Test:** contract tests for v1, webhook signing/retry tests, and an e2e scenario (key, then subscribe, then a stop in plantsim, then a signed webhook arrives).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
