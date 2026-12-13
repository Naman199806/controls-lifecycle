# Security overview (for plant IT and OT security)

This document explains what Controls Lifecycle (Racklore) touches, what leaves the plant, where it
is stored, how long it is kept and how it is protected. Each technical statement names the file
that implements it, so your team can check it. Where something is not built yet, we say so.
We hold **no security certification today** (no SOC 2, no ISO 27001). SOC 2 is planned; see
`security-questionnaire.md`, section A.

Paths are relative to the repository root.

## 1. What the product works with

The product covers **all plant equipment**, not only PLCs. It builds an installed base and a
risk view from files the plant already has:

| Input | Typical source | How it arrives |
|---|---|---|
| Asset / equipment list | IBM Maximo, SAP PM (IE05 / IH08), Fiix, or any CSV / Excel list | Browser upload (`/import/assets`) |
| PLC project exports | Studio 5000 `.L5X`, TIA Portal `.aml`, GX Works2/3 `.csv` | Browser upload, or the optional on-site collector |
| OEM manuals and spare-parts lists | PDF, up to 25 MB | Browser upload on a machine's Manuals tab |
| Nameplate photos | JPEG / PNG / WebP from a phone | Browser upload (walkdown or device page) |
| Storeroom list | CSV: part number and quantity on hand | Browser upload |
| Work-order history | Maximo, SAP PM (IW39 / IW49), Fiix, or generic CSV | Browser upload |

`data-request.md` lists exactly which exports to ask for and what to strip before sending them.

## 2. Read-only toward plant systems

| Claim | Evidence |
|---|---|
| Nothing connects to a PLC, HMI, MES, CMMS or historian. We read **files** a person exported. | Repository rule "Read-only toward plant systems, always" (`CLAUDE.md`). No module contains a PLC, MES or CMMS client. |
| Maximo, SAP and Fiix are never called. You export a CSV / Excel file and upload it. | `packages/parser/src/parser/assets/`, `packages/parser/src/parser/workorders/` (file readers only) |
| The optional collector has no industrial protocol library and opens no listening socket. | `services/collector/pyproject.toml` (runtime deps: `httpx`, `defusedxml`, our parser); `services/collector/src/collector/` |
| The collector opens source files read-only and never moves, renames or deletes them. | `services/collector/src/collector/scanner.py`, `docs/collector.md` |
| The AI copilot cannot act on plant systems. Its tools only read data passed in the request. | `packages/ai/src/ai/features/copilot/tools.py` |

## 3. Data flow and where data lives

```mermaid
flowchart LR
  subgraph Plant["Plant (customer)"]
    USER["Plant user<br/>browser"]
    COL["Collector (optional)<br/>Windows service<br/>outbound only"]
  end
  NET["Netlify<br/>web app code<br/>(HTML, JS)"]
  API["Render<br/>API + background jobs<br/>(US East, Virginia)"]
  DB[("Supabase Postgres<br/>row-level security")]
  ST[("Supabase Storage<br/>private bucket")]
  AUTH["Supabase Auth<br/>sign-in"]
  LLM["OpenAI API<br/>(AI features only)"]

  USER -- "1. loads the app (HTTPS)" --> NET
  USER -- "2. signs in (HTTPS)" --> AUTH
  USER -- "3. uploads and reads data<br/>(HTTPS + signed token)" --> API
  COL -- "HTTPS 443, API key" --> API
  API --> DB
  API --> ST
  API -. "only text or images an AI<br/>feature needs (section 6)" .-> LLM
```

In words: **browser → Netlify → Render API → Supabase Postgres / Storage.** Netlify serves the web
app's code. Your browser then sends data **directly to the API on Render** over HTTPS; uploaded
files and records do not pass through Netlify. The API checks the sign-in token, parses the
file, and writes the results to Supabase Postgres and the original file to Supabase Storage.

| Component | Provider | What it holds | Evidence |
|---|---|---|---|
| Web app | Netlify | App code only. No customer data is stored there. | `apps/web/netlify.toml`, `apps/web/lib/api/client.ts` |
| API and jobs | Render (region `virginia`) | Nothing permanent. Jobs run in the API process; job status is kept in memory and is lost on restart. Disk is temporary. | `infra/render/render.yaml`, `services/api/src/api/core/inline_jobs.py` |
| Database | Supabase Postgres | Plants, lines, machines, devices, asset rows, storeroom, work orders, review queue, risk scores, AI usage counts, user and tenant records | `db/migrations/` |
| Files | Supabase Storage (private bucket `documents`) | The original uploaded files, under a `<tenant_id>/` folder | `packages/jobqueue/src/jobqueue/storage_s3.py`, `docs/runbooks/deploy-free.md` |
| Sign-in | Supabase Auth | User email, sign-in records | `docs/auth.md` |
| AI (optional) | OpenAI | Nothing kept by us; see section 6 | `packages/ai/src/ai/providers/openai_client.py` |

The Supabase project region is fixed when the project is created; we tell you the region in
writing before the pilot starts. The repository also contains a larger deployment shape
(`docs/runbooks/deploy.md`: Fly.io, Redis, Vercel). Pilots do **not** use it; if that changes,
we update this document and the subprocessor list first.

**The whole uploaded file is kept, not only the extracted part list.** An `.L5X` export includes
program logic and tag names; a manual may be confidential to the OEM. Treat these files as
plant-confidential, and upload only what the pilot needs (`data-request.md`).

## 4. Encryption

| Path | Protection | Evidence |
|---|---|---|
| Browser to Netlify, Render and Supabase | HTTPS (TLS) on every hop | Provider defaults; `docs/runbooks/deploy-free.md` |
| Collector to API | HTTPS. `http://` is refused unless `allow_insecure_http = true` (lab only). Certificates are verified. | `services/collector/src/collector/config.py`, `client.py` |
| API to Supabase | TLS connection to Postgres and to the Storage S3 endpoint | `DATABASE_URL`, `S3_ENDPOINT_URL` in `docs/runbooks/deploy-free.md` |
| Database and files at rest | Encrypted at rest by Supabase (provider control, not our code) | [supabase.com/security](https://supabase.com/security) |
| API keys and invite tokens | Stored only as SHA-256 hashes | `services/api/src/api/core/auth.py` (`hash_api_key`), `packages/store/src/store/tenants.py` |

Customer-managed encryption keys are not supported on this stack.

## 5. Tenant isolation (row-level security)

Each customer is a tenant. **The database enforces isolation, not application filters.**

- **Row-level security on every tenant table**, with `ENABLE` and `FORCE ROW LEVEL SECURITY` and a
  tenant policy (`db/migrations/0001_core_schema.sql` to `0016_asset_register.sql`). A migration
  test fails if any table with a `tenant_id` lacks RLS (`db/tests/test_migrations.py`,
  `test_every_tenant_table_has_rls_and_policy`).
- **Every user request runs in a database session bound to the caller's tenant**, so Postgres
  decides what rows are visible (`packages/store/src/store/session.py`, `tenant_session`).
- **The tenant comes only from the verified sign-in token or API key**, never from the request
  body or URL (`services/api/src/api/core/auth.py`; `docs/security-review-2026-12.md`, check 5).
- **Tests prove tenant B cannot read tenant A** through any repository
  (`packages/store/tests/test_store_repos_db.py`).
- **Files** are stored under a `<tenant_id>/` prefix; a reference that would leave that prefix is
  refused before any read or write (`packages/jobqueue/src/jobqueue/documents.py`).

## 6. AI usage

**AI proposes; a person confirms; fixed rules decide.**

- Parsers, spare matching, risk scores and compatibility verdicts are deterministic code with
  cited sources. **AI never decides whether a part is compatible or safe to install**
  (`CLAUDE.md`, `packages/rules/`).
- Every AI result is labelled "AI suggestion · needs review" and waits in the review queue until a
  person accepts or rejects it. Nothing an AI proposes is used as confirmed data before that.
- **No customer data is used to train models.** We do not train or fine-tune models. OpenAI's API
  terms state that API data is not used for training unless the customer opts in; we have not
  opted in ([openai.com/enterprise-privacy](https://openai.com/enterprise-privacy/)).
- We do not store prompts or responses. We log the feature, model, token counts and cost per call
  (`llm_call_log`; test `test_llm_call_log_is_insert_only_and_stores_no_prompt` in
  `db/tests/test_migrations.py`).

What is sent to the model provider, per feature:

| AI feature | Sent to the provider | Code |
|---|---|---|
| Asset list clean-up | For rows the fixed rules could not read: the row's description, manufacturer, model and category text, up to 300 characters per row. The asset number is sent as the row's id. Not serial numbers or locations. | `packages/parser/src/parser/assets/mapping.py` (`_ai_text`), `packages/ai/src/ai/features/asset_normalize.py` |
| Manual parts reader | Only lines from the PDF that the fixed parts-table rules could not read, with their page numbers, plus the machine name as context | `packages/ai/src/ai/features/manual_parts.py` |
| Nameplate reader | The photo the user uploads, and an optional text hint | `packages/ai/src/ai/features/nameplate.py` |
| Maintenance copilot | The question, chat history, and facts it looks up about devices and storeroom items | `packages/ai/src/ai/features/copilot/` |
| Migration plan | The installed device, candidate parts with their rule verdicts, logic references and spare matches | `packages/ai/src/ai/features/migration/plan.py` |
| Lifecycle research | A catalog number, manufacturer and text of public vendor web pages. No customer data. | `packages/ai/src/ai/features/lifecycle_research.py` |

Never sent: whole export files, storeroom files, work-order files, API keys, passwords, user emails.

**Turning AI off.**
- *Whole pilot:* we run your pilot with no AI provider configured. Every AI step then reports
  "not configured" and sends nothing; imports and reports still work
  (`services/api/src/api/deps.py`, `get_llm_dep`; `services/worker/src/worker/jobs_manuals.py`).
- *Per user or key:* the nameplate, copilot and migration-plan routes require the `ai:use`
  scope; without it they return 403 and send nothing. **Gap, stated plainly:** asset-list
  clean-up and the manual parts reader currently run on `ingest:write` and do not check `ai:use`.
  If your site wants AI off, ask for the whole-pilot setting above. A self-service tenant
  switch is not built yet.

## 7. Authentication and access

| Who | How | Evidence |
|---|---|---|
| Plant users | Supabase Auth: email magic link or Google sign-in. The API checks signature, expiry, audience and issuer; `alg: none` and algorithm swaps are rejected. | `services/api/src/api/core/auth.py`, `docs/auth.md` |
| Collector | `X-API-Key`, created by a tenant admin, shown once, stored hashed, scoped (`ingest:write`), revocable | `services/api/src/api/routes/api_keys.py` |
| Roles | `owner`, `admin`, `member`; invites expire after 7 days and are single-use | `docs/auth.md` |
| Per-route permission | Each route requires one scope (`ingest:write`, `plant:read`, `ai:use`, ...) | `ROUTE_SCOPES` in `services/api/src/api/core/auth.py` |
| Our staff | Production secrets live only in the Render, Netlify and Supabase dashboards, never in the repository. The people with access are named in the pilot agreement. | `docs/runbooks/deploy-free.md` |

SAML SSO and enforced MFA are not built; sign-in inherits MFA from Google Workspace if you use it.

## 8. Logging

- API logs are JSON lines: time, level, request id, tenant id, event, duration, error code. No
  query strings, headers, bodies, file contents, tokens or prompts
  (`services/api/src/api/core/logging.py`, `tests/security/test_exposure_and_logs.py`).
- Logs are held by Render under its retention; we do not send them to any other service on the
  pilot stack.
- The collector keeps a local audit log of paths, hashes and outcomes on your host
  (`services/collector/src/collector/audit.py`).
- **Product analytics (adoption funnel).** To see where new people get stuck we record six
  product events: invited, first login, first upload, first stop viewed, first fix logged, first
  result viewed. Each carries your company, a role, a line, an opaque account id and a time. It
  holds no names, email addresses, file contents or screen recording. After the first upload and
  first fix we ask one optional "Was this easy?" question (1 to 5 and a comment). **Each company
  can switch this off in Settings > Product analytics; off means nothing is recorded and the
  question is never shown.** Today (sample mode) events stay in the browser's local storage; the
  server-side events table is not built yet, and this section will be updated when it is
  (`apps/web/features/adoption-funnel/store.ts`, `logic.ts` `shouldRecord`).

## 9. Retention and deletion

| Data | Kept | Evidence |
|---|---|---|
| Database rows for your tenant | Until the tenant is deleted. Deleting the tenant removes every tenant row (`on delete cascade`). | `db/migrations/` |
| Uploaded files | Until deleted, under `<tenant_id>/` in Supabase Storage | `packages/jobqueue/src/jobqueue/storage_s3.py` |
| Job status | In memory on Render; gone on restart or redeploy | `services/api/src/api/core/inline_jobs.py` |
| Logs | Per Render's log retention | Render plan |
| Database backups | Per Supabase's backup schedule for the project's plan | [supabase.com/security](https://supabase.com/security) |
| Collector queue and audit log | On your host, under your control | `state_dir` in `collector.toml` |

**Deletion at the end of a pilot, or any time you ask:** we export your data to you if you want
it, then delete the tenant (all rows), delete the `<tenant_id>/` folder in Storage, revoke all
keys and invites, and confirm in writing within 10 business days. Backups age out on Supabase's
schedule; we tell you the date by which the last one expires. Deletion is run by us; a
self-service "delete my tenant" button is not built yet.

## 10. Subprocessors

| Subprocessor | What it does for us | Data it handles | Security information |
|---|---|---|---|
| Supabase | Database, file storage, sign-in | All stored customer data, user emails | [supabase.com/security](https://supabase.com/security) |
| Render | Runs the API and background jobs | All data in transit through the API; logs | [render.com/security](https://render.com/security) |
| Netlify | Serves the web app's code | Page requests (IP address, browser); no uploaded data | [netlify.com/security](https://www.netlify.com/security/) |
| OpenAI | AI features (optional; off on request) | Only what section 6 lists | [openai.com/security-and-privacy](https://openai.com/security-and-privacy/) |

The code can also use Anthropic as the AI provider. We do not use it for pilots; if that changes,
we tell you before, and update this list.

## 11. Independent checks

- Attacker-style review with regression tests: `docs/security-review-2026-12.md`, `tests/security/`
  (XXE and entity bombs, JWT algorithm confusion, tenant-id injection, SSRF, log exposure, CSV
  formula injection).
- Untrusted XML is parsed with `defusedxml` only (`tests/security/test_xml_entities.py`). PDFs are
  read as text only; no JavaScript or embedded files are run (`packages/parser/src/parser/documents/pdf.py`).
- An external penetration test is planned and not yet scheduled.
