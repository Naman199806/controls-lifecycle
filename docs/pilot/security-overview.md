# Security overview (for plant IT and OT security)

This document explains what Controls Lifecycle touches, what leaves the plant and how it is
protected. Every technical statement cites the file that implements it, so your team can verify it.
Where something is not built yet, we say so.

Paths are relative to the repository root.

## 1. Architecture

```mermaid
flowchart LR
  subgraph Plant["Plant network (customer)"]
    ENG["Engineer workstation<br/>(Studio 5000, TIA Portal, GX Works)"]
    SHARE[("Export folder<br/>.L5X / .aml / .csv")]
    COL["Collector<br/>Windows service<br/>no inbound ports"]
    PLC["PLCs, HMIs, MES, CMMS"]
    ENG -- "engineer exports file<br/>(existing practice)" --> SHARE
    COL -- "read-only file access" --> SHARE
    ENG -. "existing engineering link<br/>(not ours)" .- PLC
  end

  subgraph Cloud["Controls Lifecycle (hosted)"]
    API["API<br/>FastAPI, stateless"]
    Q[("Redis<br/>job queue")]
    W["Worker<br/>parsers + rules"]
    DB[("Postgres<br/>row-level security")]
    OBJ[("Object storage<br/>SSE encrypted")]
    WEB["Web app"]
  end

  LLM["AI provider<br/>(optional)"]
  USER["Plant user<br/>browser"]

  COL -- "HTTPS 443 outbound only<br/>X-API-Key" --> API
  USER -- "HTTPS" --> WEB
  WEB -- "HTTPS + Supabase JWT" --> API
  API --> Q --> W
  API --> DB
  W --> DB
  API --> OBJ
  W --> OBJ
  API -. "only AI features,<br/>only with ai:use scope" .-> LLM
```

There is **no arrow from our software to the PLCs**. The collector does not have the code to
make one (section 3).

Components and where they live:

| Component | Code | Hosting (staging today) |
|---|---|---|
| Collector | `services/collector/` | Customer Windows host |
| API | `services/api/` | Fly.io (`infra/fly/fly.api.toml`) |
| Worker | `services/worker/` | Fly.io (`infra/fly/fly.worker.toml`) |
| Web | `apps/web/` | Vercel |
| Postgres + Auth | `db/migrations/` | Supabase |
| Queue | `packages/jobqueue/` | Upstash Redis |
| Documents | `packages/jobqueue/src/jobqueue/storage_s3.py` | S3-compatible bucket |

Source: `docs/runbooks/deploy.md` (staging topology). Production hosting and region for a pilot are
agreed per customer; see `pilot-plan.md`.

## 2. Data flow: what leaves the plant and what never does

**Leaves the plant (only through the collector or a user's browser upload):**

| Data | Why | Where it goes |
|---|---|---|
| Controller export files an engineer already saved to the watched folder: `.L5X` (Rockwell), `.aml` (Siemens AutomationML), `.csv` (Mitsubishi GX Works export, storeroom list) | Build the installed base | API, then object storage and Postgres |
| File metadata: name, SHA-256, size | Dedupe and audit | API |
| Optional, user-initiated: a nameplate photo | AI reads the label | API, then the AI provider |

The **whole export file** is uploaded and stored, not just the extracted part list. An `.L5X` file
contains program logic and tag names, so treat it as plant-confidential. The collector's default
include list is `*.L5X *.aml *.csv` (`services/collector/src/collector/config.py`); you can narrow
it with `include` and by choosing which folders it watches.

**Never leaves the plant:**

- Anything from a live controller, HMI, historian, MES or CMMS. The collector has no protocol
  libraries and opens no connection except to the API (or your proxy).
- `.ACD` project files or any file outside the watched folders and include patterns.
- Files that fail local pre-validation: empty, over `max_file_mb`, or XML that does not parse
  (`services/collector/src/collector/prevalidate.py`). They are audited locally and skipped.
- The collector's local queue and audit log (`state_dir`), which hold paths and hashes only.
- Windows credentials. The collector authenticates with its own API key, not a domain account.

## 3. Read-only guarantee

| Claim | Evidence |
|---|---|
| The collector never connects to PLCs, HMIs, MES or CMMS | Its only runtime dependencies are `httpx`, `defusedxml` and our `parser` package (`services/collector/pyproject.toml`). No industrial protocol library (EtherNet/IP, S7, OPC UA, Modbus). The only sockets it opens go to `api_url` or `proxy` (`services/collector/src/collector/client.py`, `doctor.py`). |
| It never modifies source files | Files are opened read-only; never moved, renamed or deleted (`services/collector/src/collector/scanner.py`, `docs/collector.md`). A read-only share or NTFS ACL is enough, and we recommend it. |
| It listens on nothing | No server socket in `services/collector/src/`. No inbound firewall rule is needed. |
| The product never writes to a plant system | Repository rule: "Read-only toward plant systems, always" (`CLAUDE.md`). No module contains a PLC, MES or CMMS write client. |
| The AI copilot cannot act on plant systems | Its tools only read the data passed in the request (`packages/ai/src/ai/features/copilot/tools.py`); the system prompt states read-only access (`packages/ai/src/ai/features/copilot/agent.py`). |

## 4. Encryption

| Path | Protection | Evidence |
|---|---|---|
| Collector to API | TLS (HTTPS, port 443). `http://` is refused unless `allow_insecure_http = true` (lab only). Certificates are verified (httpx default; we never pass `verify=False`). | `services/collector/src/collector/config.py`, `client.py` |
| Browser to web and API | HTTPS. The API host forces HTTPS. | `infra/fly/fly.api.toml` (`force_https = true`) |
| Uploaded documents at rest | S3 server-side encryption on every object, `AES256` by default; `aws:kms` with your own key id is supported (`S3_SSE`, `S3_KMS_KEY_ID`). | `packages/jobqueue/src/jobqueue/storage_s3.py` |
| Postgres at rest | Supabase-managed storage encryption (provider control, not our code). | `docs/runbooks/deploy.md` |
| API keys and invite tokens at rest | Stored only as SHA-256 hashes. | `services/api/src/api/core/auth.py` (`hash_api_key`), `packages/store/src/store/tenants.py` |

**Gap, stated plainly:** staging currently uses the local document store on an ephemeral disk
(`DOCUMENT_ROOT` in `infra/fly/fly.api.toml`). A pilot environment must set `DOCUMENT_STORE=s3`
so documents are encrypted and durable. This is a deployment setting, checked in the pilot
readiness step (`pilot-plan.md`, week 0).

## 5. Tenant isolation

Each customer is a tenant. Isolation is enforced by Postgres, not by application filters.

- **Row-level security on every tenant table**, with `ENABLE` and `FORCE ROW LEVEL SECURITY` and a
  tenant policy (`db/migrations/0001_core_schema.sql` onward). A migration test fails if a new
  table with `tenant_id` lacks RLS: `db/tests/test_migrations.py`
  (`test_every_tenant_table_has_rls_and_policy`).
- **Every user request runs as the `authenticated` role with the caller's tenant in the JWT
  claims**, so the database decides what is visible (`packages/store/src/store/session.py`,
  `tenant_session`). Repositories never filter by tenant themselves.
- **The tenant comes only from the verified credential**, never from the request body or query
  (`services/api/src/api/core/auth.py`; `docs/security-review-2026-12.md`, check 5).
- **Tests that tenant B cannot read tenant A** through any repository:
  `packages/store/tests/test_store_repos_db.py`
  (`test_tenant_b_cannot_see_tenant_a_through_any_repository`, `test_cross_tenant_document_is_rejected`).
- **Documents** are stored under a `<tenant_id>/` prefix and a reference that could escape it is
  refused before any I/O (`packages/jobqueue/src/jobqueue/documents.py`, `storage_s3.py`).
- **The bypass role (`service_role`)** is used only by the worker and admin code, never on a user
  request path (`docs/security-review-2026-12.md`, check 7).

## 6. Authentication and authorization

| Who | How | Evidence |
|---|---|---|
| Plant users (web) | Supabase Auth: email magic link or Google sign-in. The API verifies the JWT signature, `exp`, `aud`, `iss`; `alg: none` and algorithm swaps are rejected. | `apps/web/app/login/page.tsx`, `services/api/src/api/core/auth.py`, `docs/auth.md` |
| Collector | `X-API-Key`. Keys are created by a signed-in tenant admin, shown once, stored as SHA-256 hashes, compared in constant time, scoped (e.g. `ingest:write`), revocable. A key cannot mint other keys. | `services/api/src/api/routes/api_keys.py`, `db/migrations/0004_api_keys.sql` |
| Roles inside a tenant | `owner`, `admin`, `member`; invites expire after 7 days and are single-use. | `docs/auth.md`, `packages/store/src/store/tenants.py` |
| Per-route permission | Each route requires exactly one scope (`ingest:write`, `plant:read`, `ai:use`, ...). | `services/api/src/api/core/auth.py` (`ROUTE_SCOPES`) |

**SAML / enterprise SSO:** not wired in the web app today. Supabase Auth supports SAML SSO as a
project setting; enabling and testing it with your identity provider is a pilot option, not a
current feature. Corporate Google Workspace sign-in works now.

## 7. Logging

- API logs are JSON lines: `ts, level, service, request_id, tenant_id, event, duration_ms, code`
  (`services/api/src/api/core/logging.py`, `docs/ARCHITECTURE.md` section 3).
- The access log records method, path, status, duration and error code only: no query string,
  no headers, no body (`tests/security/test_exposure_and_logs.py`).
- Auth failures log a short reason code, never the token or key (`services/api/src/api/core/auth.py`).
- Worker logs are JSON lines that never carry prompts or file contents; failures log the error
  class only (`services/worker/src/worker/logs.py`; `docs/security-review-2026-12.md`, check 11).
- LLM usage is logged as feature, model, token counts and cost; **no prompt or response text is
  stored** (`db/migrations/0002_machine_first_and_provenance.sql`, `llm_call_log`; test
  `test_llm_call_log_is_insert_only_and_stores_no_prompt` in `db/tests/test_migrations.py`).
- Optional Sentry reporting strips bodies, headers, cookies, users and local variables
  (`docs/runbooks/observability.md`, `scrub_event`).
- The collector keeps a local append-only audit log of paths, hashes and outcomes, never file
  contents (`services/collector/src/collector/audit.py`).

## 8. AI data handling

Parsers, spare matching and compatibility verdicts are deterministic code with cited sources.
**No AI is used to read your export files or to decide whether a part is safe to install**
(`CLAUDE.md`; `packages/rules/`). AI features propose and explain only.

| AI feature | What is sent to the AI provider | Route / code |
|---|---|---|
| Nameplate reader | The photo the user uploads, plus an optional text hint | `POST /nameplate`, `packages/ai/src/ai/features/nameplate.py` |
| Maintenance copilot | The user's question, chat history, and the tool results it requests over the devices and storeroom items in the request (names, catalog numbers, bin locations, match results) | `POST /copilot/ask`, `packages/ai/src/ai/features/copilot/` |
| Migration plan | The installed device, candidate parts with their rule verdicts, logic references and spare matches from the request | `POST /migration/plan`, `packages/ai/src/ai/features/migration/plan.py` |
| Lifecycle research | A catalog number, manufacturer, and text of public vendor web pages. No customer data. Not reachable from any API route today. | `packages/ai/src/ai/features/lifecycle_research.py`, `services/worker/src/worker/jobs_lifecycle.py` |

Not sent to the AI provider: raw export files, program logic, storeroom files, API keys, user
emails. The provider is OpenAI or Anthropic, chosen by the operator (`AI_PROVIDER` in
`packages/ai/src/ai/core/config.py`); calls go to the provider's API under its API data terms.

**Turning AI off.**
- *Per user or per collector key:* every AI route requires the `ai:use` scope
  (`services/api/src/api/routes/copilot.py`, `nameplate.py`, `migration.py`). A principal without
  it gets 403 and nothing is sent. For a tenant that opts out, we grant `ai:use` to none of its
  users or keys; a user's `admin` claim does not bypass this (`Principal.has_scope` in
  `services/api/src/api/core/auth.py`).
- *Whole deployment:* without a configured provider, AI routes return 503 and the migration plan
  falls back to the deterministic ranking (`services/api/src/api/deps.py`, `get_llm_dep`).
- *Not yet built:* a self-service tenant setting that switches AI off for everyone in the tenant.
  Today the opt-out is applied by us through scopes, at your request.

## 9. Data retention and deletion

| Data | Retention today | Evidence |
|---|---|---|
| Postgres tenant data (plants, machines, devices, documents index, storeroom, reviews, LLM usage) | Kept until the tenant is deleted. Deleting the tenant row cascades to every tenant table. | `on delete cascade` foreign keys in `db/migrations/0001_core_schema.sql` to `0007_tenant_invites.sql` |
| Uploaded export files | Kept in object storage under `<tenant_id>/` until deleted. | `packages/jobqueue/src/jobqueue/storage_s3.py` (`object_key`) |
| Job status (Redis) | 7 days; idempotency keys 24 hours; worker results 24 hours. | `packages/jobqueue/src/jobqueue/status.py`, `services/worker/src/worker/app.py` |
| Collector queue and audit log | On the customer host, under your control. | `state_dir` in `collector.toml` |
| Database backups | Supabase daily backups / PITR per plan. | `docs/runbooks/deploy.md` (rollback) |

**Deletion process today** is operator-run, not self-service: at the end of a pilot, or on
request, we delete the tenant row (cascading all tenant rows), delete the `<tenant_id>/` prefix
from object storage, revoke the collector keys, and confirm in writing. Backups age out on the
provider's schedule. A self-service "delete my tenant" endpoint and configurable retention are
not built yet. See `pilot-plan.md` (exit).

## 10. Independent checks

- Attacker-style security review with tests: `docs/security-review-2026-12.md` and `tests/security/`
  (SSRF, XXE / billion laughs, JWT `alg` confusion, timing, tenant id injection, log exposure,
  CSV formula injection).
- Untrusted XML is parsed with `defusedxml` only, in the API and the collector
  (`tests/security/test_xml_entities.py`).
- Known residual risk: DNS rebinding in the (currently unreachable) lifecycle web fetcher; mitigated
  by egress rules at the infrastructure level (`docs/security-review-2026-12.md`).
