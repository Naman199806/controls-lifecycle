# worker

Celery 5 worker for heavy jobs. No business logic: jobs call public APIs of `parser`, `rules` and `ai`.

- `worker.submit.submit(kind, params, *, request_id, tenant_id, idempotency_key=None) -> job_id`
- `worker.submit.get_status(job_id, tenant_id)`
- Jobs take document references (never raw bytes) resolved through a `DocumentStore`.
- Tests run eager with in-memory stores: `pytest services/worker`.

See `docs/runbooks/worker.md` for operations.
