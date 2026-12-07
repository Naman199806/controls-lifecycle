# 45 Load and scale test

Own: `tests/load/**` (k6 scripts + data generator), `docs/runbooks/capacity.md`, and fixes ONLY for proven bottlenecks
(one commit per fix with before/after numbers).

- Data generator: 10 tenants x 3 plants x 30 machines x ~110 devices (~100k devices), storerooms with 5k items each, via
  store repositories against a local Postgres (make up).
- k6 scenarios against the API (API keys per tenant): list endpoints with pagination, machine coverage, risk for a 300-device
  machine, verdict calls, ingest via jobs (10 concurrent uploads of a 2,000-module L5X), copilot with FakeLLM provider
  (add a `AI_PROVIDER=fake` option in ai.core.config for load testing only; allowed edit).
- Targets (record actual): p95 < 300 ms for list/get, < 800 ms coverage/risk, ingest job < 30 s at 10 concurrent, zero
  cross-tenant results (assert in k6 checks), error rate < 0.1%.
- Check query plans for the slow ones (EXPLAIN ANALYZE) and add missing indexes in a new migration if needed.
- docs/runbooks/capacity.md: results table, bottlenecks, recommended instance sizes for pilot (1-3 plants) and 50 tenants.
