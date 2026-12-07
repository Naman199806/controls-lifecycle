# Runbook: worker service

The worker runs heavy jobs (`ingest_file`, `extract_nameplate`, `refresh_lifecycle`) off the request path.
The API returns 202 + `job_id`; clients poll `GET /jobs/{id}`.

## Start
- Full stack: `docker compose -f infra/docker-compose.yml up --build`
- Worker only: `celery -A worker.app:app worker --loglevel=INFO --concurrency=2 --prefetch-multiplier=1`
- Env: `REDIS_URL`, `DOCUMENT_ROOT`, `LOG_LEVEL`, `LLM_PROVIDER`. Secrets come from `.env`, never committed.

## Scale
- More throughput: `docker compose up --scale worker=N` or raise `--concurrency`.
- Prefetch stays at 1 and `acks_late` is on, so a long job never hides queued work and a crashed worker's job is redelivered.

## Inspect
- Liveness: `celery -A worker.app:app inspect ping`
- Active/reserved: `celery -A worker.app:app inspect active` / `reserved`
- Queue depth: `redis-cli llen celery`
- Job state: `GET /jobs/{id}` (states come from the job status store, not Celery's result backend).

## Failure codes
| Code | Meaning | Retried? |
|---|---|---|
| `PARSER_*_INVALID` | Input file is malformed | No |
| `AI_NAMEPLATE_*` | Bad image or model output | No |
| `AI_PROVIDER_NOT_CONFIGURED` | No LLM provider set | No (set `LLM_PROVIDER`, resubmit) |
| `WORKER_DOCUMENT_NOT_FOUND` | Reference not in the document store | No |
| `WORKER_UNSUPPORTED_FILE_TYPE` | Unknown extension | No |
| `JOB_RETRIES_EXHAUSTED` | Transient error persisted after 5 retries | Already retried |
| `JOB_INTERNAL_ERROR` | Unclassified error | No; see logs |

## Retries and dead letters
Transient errors retry up to 5 times with exponential backoff plus jitter. After the last retry the job is
marked failed with `JOB_RETRIES_EXHAUSTED` and a dead-letter log line is written
(`event=job_dead_letter`). Search logs for it: `... | jq 'select(.event=="job_dead_letter")'`.
To reprocess, resubmit with a new `Idempotency-Key` (the same key returns the old job for 24 h).

## Logs
JSON lines with `ts, level, service, request_id, tenant_id, event, duration_ms, code`.
Follow one request across API and worker by `request_id`.

## Redis outage
- Submissions fail fast; the API should return 503. Queued work persists (AOF is on).
- Workers reconnect automatically when Redis returns. Jobs that were in flight are redelivered (`acks_late`), so
  jobs must stay idempotent.
- Idempotency keys and statuses live in Redis; if the volume is lost, clients may see unknown job ids and should resubmit.
