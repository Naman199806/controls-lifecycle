# Runbook: observability

Traces, metrics and error reports for the API and the worker. Everything is opt-in:
with no env vars set, the app behaves exactly as before. There are no exporters, no Sentry,
and no `traceparent` in job kwargs.

## Enable
| Env var | Effect | Unset |
|---|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Starts OTLP/HTTP span export. FastAPI, SQLAlchemy and Celery are instrumented. | Tracing is a no-op. |
| `SENTRY_DSN` | Sends errors to Sentry through `scrub_event`. | No Sentry. |

Install the optional extras (`otel`, `sentry`) in deployments that use them. The code
imports them lazily, so a missing extra only disables the feature.

## Traces
- The API's server spans carry `request_id` (from `X-Request-ID`) as a span attribute.
- Job submit adds a W3C `traceparent` to the job kwargs (`jobqueue.tracing.inject`).
- The worker pops it in `task_prerun` (`worker.telemetry.install`) and continues the trace.
  This makes the span `job worker.<task>` a child of the API request span.
- JSON logs in both services include `trace_id` when a span is active. To find the logs for
  one trace, search for that trace_id.

## Metrics: `GET /metrics` (Prometheus text format)
| Metric | Labels |
|---|---|
| `http_requests_total` | method, route (the route template, not the raw path), status |
| `http_request_duration_seconds` (histogram) | method, route, status |
| `jobs_submitted_total` | kind |
| `llm_calls_total` | feature, model |
| `llm_tokens_total` | feature, model, direction (`input` or `output`) |
| `llm_cost_usd_total` | feature, model |
| `rate_limit_rejections_total` | route |

- A request that matches no route, including a 429 sent before routing, gets `route="unmatched"`.
  This keeps cardinality bounded.
- The metrics live in memory for each process. Scrape every API replica.
- LLM callers report usage with `api.core.telemetry.record_llm_call(feature, model, usage, cost_usd)`.
  Prompt text is never recorded.

Useful queries:
- Error rate: `sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))`
- p95 latency: `histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket[5m])))`
- LLM spend per day: `sum by (feature) (increase(llm_cost_usd_total[1d]))`

## Sentry scrubbing (`scrub_event`)
- Requests keep only `method` and `url`, and the query string is removed from the URL.
  Bodies, headers, cookies and env are dropped.
- `user` is dropped. Local `vars` are removed from stack frames. Breadcrumb `data` is dropped.
- In `extra` and `contexts`, any key matching key/token/secret/password/authorization/cookie/
  session/dsn/credential becomes `[Filtered]`.
- `send_default_pii=False`.

## Troubleshooting
- No spans arrive: check that `OTEL_EXPORTER_OTLP_ENDPOINT` is set in **both** api and worker,
  and that the `otel` extra is installed.
- The worker trace is detached from the API: the job was submitted outside a request span,
  or the dispatcher is not wrapped with `metered_dispatcher` / `traced_dispatcher`.
- `/metrics` returns 401: add it to the auth exempt paths, or scrape with an API key
  (see the PR's open question).

## Pilot health: errors, synthetic checks, per-tenant view (brief 279)
Self-hosted and always on; no new paid service. Sentry above still works beside it.
- **Error reports:** every 5xx or unhandled API error and every browser error (`apps/web/lib/telemetry`) is stored with its
  request id, the route template and a cut message, **scrubbed** (`api/core/scrub.py`: e-mails, tokens, passwords, connection
  strings, IPs, phones, user folders, data file names) and grouped by fingerprint. Bounded: 200 groups, 5 request ids each.
  The log is per API process, like `/metrics`.
- **`GET /admin/health`** (admin scope; page: Admin > Health checks): error groups, the latest synthetic runs and one row per
  tenant: connections fresh/stale/down, collector last seen, error rate and slowest pages. Thresholds: `api/core/tenant_health.py`.
- **Synthetic checks:** `ops/synthetic/README.md`. **Incident runbooks and the game day:** `docs/runbooks/incidents/`, `python ops/gameday.py`.
