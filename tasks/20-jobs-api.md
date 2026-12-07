# 20 Jobs API: wire the worker into the HTTP API

Own: `services/api/src/api/routes/jobs.py`, `services/api/tests/test_jobs.py`, a new e2e scenario
`tests/e2e/test_jobs_flow.py`. Do NOT edit main.py (lead wires the router), core/, or other routes.

- Endpoints: `POST /jobs/ingest` (multipart file) and `POST /jobs/nameplate` (multipart image + hint)
  -> 202 `{job_id, state}`; `GET /jobs/{job_id}` -> JobStatus (worker/status.py). Optional
  `Idempotency-Key` header passed through to the worker's idempotency.
- Use the worker's public submit API (services/worker/src/worker/submit.py) and DocumentStore; never
  put file bytes in the broker. Pass request_id (api.core.get_request_id) and tenant_id.
- Add a readiness check for Redis via `app.state.readiness` when REDIS_URL is set (register it in a
  function `register_readiness(app)` exported from routes/jobs.py; lead calls it).
- Tests: Celery eager mode, job lifecycle queued->succeeded, failure carries error code, 404 unknown id,
  idempotency returns the same job_id. e2e: upload L5X via /jobs/ingest, poll, get devices.
- Integration notes: the exact lines the lead must add to main.py.
