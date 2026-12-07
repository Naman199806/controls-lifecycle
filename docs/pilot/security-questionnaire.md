# Vendor security questionnaire (SIG Lite style)

Answers to the questions plant IT and OT security teams ask most often. Each answer has an
evidence path in this repository. **"Not yet"** means not in place today; we say what we do
instead and whether it is planned. Details: `docs/pilot/security-overview.md`.

Status key: **Yes** / **Partial** / **Not yet**.

## A. Company and compliance

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| A1 | Do you hold a SOC 2 Type II report? | Not yet | Planned; no audit report exists today. In its place we share these security docs, the code-level evidence and the security test suite. | this document |
| A2 | ISO 27001 certified? | Not yet | Not planned before SOC 2. | – |
| A3 | IEC 62443 assessment of the on-prem component? | Not yet | The collector is designed to stay outside the control zone (no inbound ports, no PLC protocols, read-only files). No formal 62443 assessment. | `services/collector/pyproject.toml`, `docs/collector.md` |
| A4 | Has a third-party penetration test been done? | Not yet | An internal attacker-style review with regression tests was done in 2026-12. An external test is planned; it is not scheduled yet. | `docs/security-review-2026-12.md`, `tests/security/` |
| A5 | Do you have written security policies (acceptable use, access control, change management)? | Partial | Engineering rules are written and enforced in CI (read-only to plant systems, safe XML parsing, no AI in verdicts, import boundaries). Company-wide HR/IT policies are not yet formalised. | `CLAUDE.md`, `docs/ARCHITECTURE.md`, `.github/workflows/ci.yml` |
| A6 | Do you carry cyber insurance? | To confirm | Answered in the commercial pack, not here. | – |

## B. Data

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| B1 | What customer data do you collect? | Yes | Controller export files (`.L5X`, `.aml`, `.csv`) placed in watched folders or uploaded by users; storeroom lists; optional nameplate photos; user email (for sign-in). No live process data. | `docs/pilot/security-overview.md` section 2 |
| B2 | Is any data pulled directly from PLCs, HMIs, MES or CMMS? | Yes (none pulled) | No. The product reads only files that engineers already exported. | `services/collector/pyproject.toml` (no protocol libraries) |
| B3 | Do export files contain sensitive IP? | Yes | Yes: `.L5X` files include program logic and tag names. The whole file is stored, encrypted, in your tenant only. You choose which folders and patterns are collected. | `services/collector/src/collector/config.py` (`include`, `folders`) |
| B4 | Where is data hosted (region)? | Partial | Staging: Fly.io `iad` (US East), Supabase, Upstash in the same region. Pilot region is agreed per customer. | `infra/fly/fly.api.toml`, `docs/runbooks/deploy.md` |
| B5 | Is data encrypted in transit? | Yes | TLS everywhere. The collector refuses `http://` outside lab mode and verifies certificates; the API forces HTTPS. | `services/collector/src/collector/config.py`, `infra/fly/fly.api.toml` |
| B6 | Is data encrypted at rest? | Yes | Documents: S3 server-side encryption (AES256 default, KMS supported). Database: Supabase-managed encryption. Keys and invite tokens stored only as SHA-256 hashes. | `packages/jobqueue/src/jobqueue/storage_s3.py`, `services/api/src/api/core/auth.py` |
| B7 | Can we bring our own encryption key? | Partial | The document store accepts a KMS key id (`S3_KMS_KEY_ID`). Customer-managed database keys are not supported. | `packages/jobqueue/src/jobqueue/storage_s3.py` |
| B8 | How is our data separated from other customers'? | Yes | Postgres row-level security on every tenant table, enforced by the database role per request; tested on every PR. Documents are stored under a per-tenant prefix with a path jail. | `packages/store/src/store/session.py`, `db/tests/test_migrations.py`, `packages/store/tests/test_store_repos_db.py` |
| B9 | How long do you keep our data? | Partial | Until the tenant is deleted. Job status expires after 7 days. No configurable retention period yet. | `packages/jobqueue/src/jobqueue/status.py`, security overview section 9 |
| B10 | Can you delete all our data on request? | Partial | Yes, operator-run: tenant delete cascades all tenant rows; object storage prefix is deleted; keys revoked; written confirmation. No self-service delete yet. Backups age out on the provider schedule. | `db/migrations/0001_core_schema.sql` (`on delete cascade`), `docs/pilot/pilot-plan.md` |
| B11 | Can we export our data? | Partial | Installed base exports to CSV from the web app (formula-injection guarded). Original files can be returned on request. No full self-service export yet. | `apps/web/lib/csv.ts`, `tests/security/test_csv_export_guard.py` |
| B12 | Do you use customer data to train AI models? | Yes (no training) | No. We do not train or fine-tune models. AI calls go to the provider's API under its API data terms. | `packages/ai/src/ai/providers/` |
| B13 | Do you sell or share data with third parties? | Yes (no) | No. Sub-processors only, listed in D1. | – |

## C. Access control and authentication

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| C1 | How do users authenticate? | Yes | Supabase Auth (email magic link, Google sign-in). The API verifies signature, expiry, audience and issuer, and pins the algorithm. | `apps/web/app/login/page.tsx`, `services/api/src/api/core/auth.py`, `docs/auth.md` |
| C2 | Do you support SAML SSO with our IdP? | Not yet | Supabase supports SAML; we can enable and test it with your IdP during the pilot. | `docs/pilot/security-overview.md` section 6 |
| C3 | Is MFA enforced? | Not yet | Sign-in inherits MFA from Google Workspace or your IdP. We do not enforce our own MFA factor yet. | – |
| C4 | Is access role-based? | Yes | Tenant roles owner/admin/member, plus one required scope per API route. | `docs/auth.md`, `ROUTE_SCOPES` in `services/api/src/api/core/auth.py` |
| C5 | How are machine (collector) credentials handled? | Yes | Per-tenant API keys created by a tenant admin, shown once, stored hashed, scoped, revocable. Never in the collector config file; read from an env var or Windows Credential Manager; never logged. | `services/api/src/api/routes/api_keys.py`, `docs/collector.md` |
| C6 | Can a leaked collector key escalate? | Yes (it cannot) | Keys cannot mint keys, cannot use tenant-management routes, and carry only their scopes (e.g. `ingest:write`). | `services/api/src/api/routes/api_keys.py`, `docs/auth.md` |
| C7 | How do your staff access production data? | Partial | Production credentials live only in the hosting platforms' secret stores, never in the repo. The named people with access are listed in the pilot agreement. No formal access review or just-in-time access yet. | `docs/runbooks/deploy.md` |
| C8 | Are invitations to our tenant controlled? | Yes | Only owner/admin invite; invite tokens are hashed, single-use, expire after 7 days; unknown, used and expired tokens all return 404. | `packages/store/src/store/tenants.py`, `docs/auth.md` |
| C9 | Is there a dev/backdoor login? | Yes (none in prod) | Dev mode exists only when `APP_ENV=dev` and no JWT secret is configured; the default is `prod`. | `services/api/src/api/core/auth.py` (`AuthConfig.dev_mode`), security review check 2 |

## D. Third parties, AI and sub-processors

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| D1 | Which sub-processors handle our data? | Yes | Fly.io (API, worker), Supabase (Postgres, auth), Upstash (job queue), Vercel (web front end), an S3-compatible storage provider, and optionally OpenAI or Anthropic for AI features. Optional: Sentry, an OTLP tracing backend. | `docs/runbooks/deploy.md`, `docs/runbooks/observability.md` |
| D2 | What data is sent to the AI provider? | Yes | Only for AI features a user invokes: nameplate photo; copilot question plus the device/spare facts it looks up; migration plan inputs. Never raw export files or program logic. | `docs/pilot/security-overview.md` section 8 |
| D3 | Can AI be disabled for our tenant? | Partial | Yes, by withholding the `ai:use` scope from all your users and keys (we apply it at your request); AI routes then return 403 and send nothing. A self-service tenant toggle is not built yet. | `services/api/src/api/routes/copilot.py`, `nameplate.py`, `migration.py` |
| D4 | Does AI decide whether a part is safe or compatible? | Yes (it does not) | No. Verdicts come from a deterministic rules engine with cited sources; AI only explains. | `packages/rules/`, `services/api/src/api/routes/migration.py` |
| D5 | Are prompts or AI responses stored? | Yes (not stored) | No. Only feature, model, token counts and cost are logged. | `db/migrations/0002_machine_first_and_provenance.sql`, `db/tests/test_migrations.py` |

## E. Application and infrastructure security

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| E1 | Do you follow a secure development lifecycle? | Partial | Every PR runs unit, database (RLS), end-to-end, contract and import-boundary checks; security regressions have tests. No formal threat-model sign-off per release. | `.github/workflows/ci.yml`, `tests/security/` |
| E2 | Do you scan dependencies for vulnerabilities? | Not yet | Planned (pip-audit, npm audit, Dependabot) in CI. | `.github/workflows/ci.yml` |
| E3 | How do you handle untrusted file input? | Yes | XML parsed with `defusedxml` only (entity expansion, external entities and DTDs refused); upload size limits enforced while streaming. | `tests/security/test_xml_entities.py`, `services/api/src/api/deps.py` |
| E4 | Are there rate limits? | Yes | Token-bucket rate limiting per client (per API key, else per source IP), clean 429 with retry time. Per-tenant quotas are not built yet. | `services/api/src/api/core/rate_limit.py` |
| E5 | Can the platform reach internal networks (SSRF)? | Yes (blocked) | The only outbound web fetcher is restricted to public HTTPS hosts, re-checked on redirects, with timeout and size cap. | `services/worker/src/worker/deps.py`, `tests/security/test_ssrf_fetcher.py` |
| E6 | Are secrets kept out of source code? | Yes | Runtime secrets live in the hosting platform's secret store; the collector refuses a config file that contains a key. | `docs/runbooks/deploy.md`, `services/collector/src/collector/config.py` |
| E7 | How are database changes deployed safely? | Yes | Numbered, additive, forward-only migrations applied in a transaction before code ships. | `infra/migrate/migrate.sh`, `docs/runbooks/deploy.md` |
| E8 | Backups and disaster recovery? | Partial | Supabase daily backups / point-in-time recovery per plan; stateless services redeploy from images. No tested DR exercise or written RTO/RPO yet. | `docs/runbooks/deploy.md` (rollback) |
| E9 | High availability? | Partial | Stateless API, rolling deploys with health checks. Staging runs a single small instance. Pilot sizing is agreed per customer. | `infra/fly/fly.api.toml`, `docs/ARCHITECTURE.md` section 4 |

## F. Logging, monitoring and incident response

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| F1 | What do you log? | Yes | JSON lines with request id, tenant id, event, status, duration, error code. No tokens, no headers, no query strings, no file contents, no prompts. | `services/api/src/api/core/logging.py`, `tests/security/test_exposure_and_logs.py` |
| F2 | Is there an audit trail on our side? | Yes | The collector writes an append-only local audit log of every file queued, skipped, uploaded or rejected. | `services/collector/src/collector/audit.py`, `docs/collector.md` |
| F3 | Do you monitor for errors and abuse? | Partial | Prometheus metrics (requests, errors, rate-limit rejections, AI usage), optional traces and scrubbed error reports. No 24/7 on-call yet. | `docs/runbooks/observability.md` |
| F4 | Do you have an incident response plan? | Not yet | No written IR plan yet (planned with SOC 2). For the pilot we propose a notification window to your named security contact, fixed in the pilot agreement. | `docs/pilot/pilot-plan.md` (roles) |
| F5 | Will you notify us of a breach? | Yes | Yes, within the window agreed in the pilot agreement (F4). | – |

## G. On-prem component (collector)

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| G1 | What firewall rules are needed? | Yes | Outbound TCP 443 to the API host (or your proxy). No inbound rules. | `docs/pilot/collector-install.md` |
| G2 | What privileges does it need? | Yes | A dedicated low-privilege service account: read on export folders, modify on its state folder. No admin rights at runtime. | `docs/collector.md` |
| G3 | Can it write to, move or delete our files? | Yes (it cannot) | It opens source files read-only and never moves or deletes them; a read-only share is enough. | `services/collector/src/collector/scanner.py` |
| G4 | Does it work behind our proxy? | Yes | `proxy = "http://host:port"` routes all API traffic through it. | `services/collector/src/collector/config.py`, `client.py` |
| G5 | How is it updated and removed? | Partial | Updated by replacing the exe and restarting the service; removed with a service uninstall. No auto-update (by design, so changes go through your change control). The exe is not code-signed yet. | `docs/pilot/collector-install.md` |
