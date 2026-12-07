# 18 Worker and job queue

Goal: heavy work (big uploads, AI extraction, lifecycle refresh) runs off the request path so the API
stays fast under load. API returns 202 + job_id; clients poll.

Own: `services/worker/**` (new: pyproject, src/worker/, tests, README), `infra/docker-compose.yml` (new),
`docs/runbooks/worker.md`.

Decisions (made, follow them)
- Celery 5 with Redis broker + result backend. Tests run in eager mode with an in-memory backend; no
  Redis needed for tests.
- Jobs call package public APIs only (`from parser import ...`, `from ai.features.nameplate import ...`).
  No business logic in the worker.

Requirements
- `worker/app.py`: Celery app from env REDIS_URL; JSON serializer only; task time limits; acks_late;
  prefetch 1; retries with exponential backoff + jitter for retryable errors (max 5); dead-letter
  logging for permanent failures.
- `worker/jobs.py`: `ingest_file(document_ref, filename, request_id, tenant_id)`,
  `extract_nameplate(document_ref, media_type, hint, request_id, tenant_id)`,
  `refresh_lifecycle(catalog_number, manufacturer, candidate_urls, request_id, tenant_id)`.
  Inputs are references (document_ref), never raw bytes in the broker; a `DocumentStore` protocol with a
  local-filesystem impl for dev and an interface for object storage later.
- Idempotency: `idempotency_key` -> same job id returned for duplicate submissions within 24 h.
- `worker/status.py`: JobStatus model {job_id, state: queued|running|succeeded|failed, result|null,
  error {code, message}|null, request_id, created_at, updated_at}.
- request_id and tenant_id propagate into every log line (JSON logs, same fields as the API).
- `infra/docker-compose.yml`: redis, postgres (supabase/postgres image or postgres:16), api, worker,
  web for local dev; healthchecks.
- Tests (eager): each job happy path with fixtures from packages/parser/tests/fixtures and FakeLLM,
  retry then success, permanent failure -> failed status with code, idempotency, request_id in logs.
- Integration notes: list the API endpoints you expect (`POST /jobs/...`, `GET /jobs/{id}`); the lead
  wires them after brief 14 merges.
