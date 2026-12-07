# 33 Observability: traces across api -> worker, metrics, error reporting hooks

Own: `services/api/src/api/core/telemetry.py` (new), `services/worker/src/worker/telemetry.py` (new),
`packages/jobqueue/src/jobqueue/tracing.py` (new: propagate trace context in job kwargs), `docs/runbooks/observability.md`,
tests. Do NOT edit main.py, core/__init__.py or jobs.py (list wiring lines under Integration notes).

- OpenTelemetry (optional dependency group `otel`): FastAPI + SQLAlchemy + Celery instrumentation; trace_id added to
  JSON log lines; request_id as a span attribute; job submit injects W3C traceparent into kwargs and the worker
  continues the trace. Exporter via OTEL_EXPORTER_OTLP_ENDPOINT; disabled (no-op) when unset.
- `/metrics` (Prometheus text) on api: request count/latency by route+status, job submit count by kind, LLM calls by
  feature/model with tokens and cost (from AI usage), rate-limit rejections.
- Sentry-compatible error hook behind SENTRY_DSN (optional), scrubbing request bodies and headers.
- Tests: traceparent round trip api -> jobqueue -> worker (in-process), metrics counters increment, no-op when
  unconfigured, scrubbing.
