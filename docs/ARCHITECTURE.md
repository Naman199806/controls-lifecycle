# Architecture

This is the contract for how the codebase is organized. Agents and humans follow it; CI enforces
the parts that can be enforced. Change it only through the lead architect.

## 1. Shape: one monorepo, libraries vs deployables

```
controls-lifecycle/
├─ packages/                 Libraries. Pure Python, no web framework, no global state.
│  ├─ core/                  Shared domain types + errors + IDs (Device, Machine, StoreroomItem, ...)
│  ├─ parsers/               File formats -> core types. No I/O beyond reading bytes given to it.
│  │  └─ src/parsers/{rockwell_l5x, rockwell_logic, siemens_aml, mitsubishi_gx, storeroom}/
│  ├─ rules/                 Deterministic verdicts (the only code that may say "compatible").
│  │  └─ src/rules/{engine, kinds/, data/}
│  └─ ai/                    LLM features. Proposes and explains; never decides compatibility.
│     └─ src/ai/{core/ (llm, fake, config, structured), providers/{openai, anthropic},
│                features/{nameplate, copilot, lifecycle_research}, evals/}
├─ services/                 Deployables. Thin: wire packages to the outside world.
│  ├─ api/                   HTTP edge (FastAPI).
│  │  └─ src/api/{main.py, core/ (settings, logging, errors, middleware, deps),
│  │              routes/ (one file per resource), schemas/ (request/response models)}
│  └─ worker/                Background jobs (ingestion, AI, lifecycle refresh). Same packages as api.
├─ apps/
│  └─ web/                   Next.js. Talks to the API only through the generated client in lib/api/.
│     └─ {app/ (routes), features/<feature>/ (components + hooks), components/ui/, lib/api/}
├─ db/                       Migrations (SQL, numbered) + migration tests.
├─ contracts/                openapi.json (generated) -> TS types for web. Single source of truth.
├─ tests/e2e/                Cross-package flows. Run on every PR.
├─ docs/                     This file, runbooks, ADRs (docs/adr/NNN-title.md).
└─ tasks/                    Agent briefs (lead-owned).
```

Today the libraries still live under `services/{parser,ai,rules}`. They move to `packages/` in
one mechanical commit right after wave 3 merges (no behaviour change, imports updated, CI green).
Until then, follow the dependency rules below with the current paths.

## 2. Dependency rules (enforced by import-linter in CI after the move)

```
core  <-  parsers  <-  rules  <-  ai  <-  services/api, services/worker
                                   web -> HTTP API only (generated client)
```
- Arrows point at what you may import. Never the reverse, never sideways between features.
- `ai` gets verdicts by calling `rules`; it never re-implements a compatibility decision.
- Nothing imports from `services/*`. Services import packages, never each other.
- Inside a package: `features/*` may use `core/*`; one feature never imports another feature.
- Web never hardcodes API shapes: types come from `contracts/openapi.json`.

## 3. Cross-cutting conventions (same everywhere, so bugs are easy to trace)

**Errors.** Each package raises typed errors from its own `errors.py`, all subclassing
`core.errors.AppError(code, message, details)`. Codes are stable strings like
`PARSER_L5X_INVALID`, `AI_PROVIDER_NOT_CONFIGURED`, `RULES_SOURCE_MISSING`. The API maps codes to
HTTP status in ONE place (`api/core/errors.py`) and returns
`{ "error": { "code", "message", "request_id" } }`. Never a stack trace to a client.

**Request IDs and logs.** Every request gets `X-Request-ID` (accepted from the client or generated).
It is attached to every log line, every job enqueued, and every LLM call log. Logs are JSON lines:
`ts, level, service, request_id, tenant_id, event, duration_ms, code`. No secrets, no prompt text,
no customer file contents in logs. Find any bug by grepping one request_id across api, worker and web.

**Config.** One `Settings` class per deployable (pydantic-settings), read from env / `.env`.
Libraries never read env vars directly, except `ai.core.config` for provider selection. Startup fails
fast with a clear message when required config is missing.

**IDs and time.** UUIDv7 for new records (sortable). All timestamps UTC, ISO 8601.

**Naming.** Python: snake_case modules, one public concept per module. Web: kebab-case files,
`features/<name>/` per screen area. Tests mirror source paths (`src/x/y.py` -> `tests/x/test_y.py`).

## 4. Built to serve many customers without breaking

- **Stateless API.** No in-process state between requests; any instance can serve any request, so
  we scale horizontally behind a load balancer.
- **Heavy work goes to the worker.** Big uploads, AI calls and lifecycle refresh run as jobs
  (queue + retries + idempotency keys). The API returns `202 + job_id`; clients poll or subscribe.
- **Tenant isolation in the database.** Postgres row-level security on every tenant table (already in
  0001/0002). Every query runs with the caller's tenant; tests assert RLS on every new table.
- **Limits everywhere.** Upload size, rows per file, devices per request, LLM tokens per call,
  per-tenant rate limits and monthly AI budget. Exceeding a limit is a clean 4xx with a code.
- **External calls are wrapped.** LLM providers and web fetches get timeouts, bounded retries with
  backoff, and a circuit breaker; provider outage degrades AI features, never the core app.
- **Uploads go to object storage**, referenced by document id; never kept on API disk.
- **Pagination** on every list endpoint (cursor based). No unbounded queries.
- **Migrations are additive** (expand, migrate, contract). Never break a running version.
- **Health:** `/health` (process up) and `/ready` (db, queue, storage reachable).

## 5. How we keep it cohesive

- **Contracts first.** A change that crosses packages starts as a contract change (types, OpenAPI,
  error code) in its own commit, reviewed by the lead, then implementations follow.
- **Cross-integration from day one.** `tests/e2e` exercises the real flow across packages on every PR.
  New capability = new e2e scenario in the same PR.
- **One owner per folder per wave.** Briefs list owned paths; shared files are lead-owned.
- **ADRs** for decisions that are expensive to reverse (docs/adr/).

## 6. Troubleshooting map

| Symptom | Look here first |
|---|---|
| Upload fails | API log for the request_id -> error code -> `parsers/<format>` tests |
| Wrong spare / verdict | `rules` verdict citations -> rule data file + source |
| Odd AI answer | `llm_call_log` by request_id (model, tokens) -> eval set for that feature |
| Slow or stuck job | worker log by request_id/job_id -> retries/circuit breaker state |
| Data visible across tenants | RLS migration tests (db/tests) |
