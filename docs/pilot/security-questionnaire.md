# Vendor security questionnaire (SIG Lite style)

Answers to the questions plant IT and OT security teams ask most often. Each **Yes** or **Partial**
answer points to a file or test in this repository, or a provider's published page. **"Not yet"**
means not in place today. Details: `docs/pilot/security-overview.md` (cited below as "overview §n").
Last checked against the code: 2026-12-21.

Status key: **Yes** / **Partial** / **Not yet**.

## A. Company and compliance

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| A1 | Do you hold a SOC 2 Type II report? | Not yet | **Planned.** No SOC 2 audit has been done and we make no SOC 2 claim. We share these documents and the code-level evidence instead. | – |
| A2 | ISO 27001 certified? | Not yet | Not certified. | – |
| A3 | IEC 62443 assessment? | Not yet | No formal assessment or certification. Our own mapping of controls is available. | `docs/security/controls-mapping.md` |
| A4 | Third-party penetration test? | Not yet | Planned, not yet scheduled. There is an internal review with regression tests. | `docs/security-review-2026-12.md` |
| A5 | Written security policies? | Partial | Engineering rules are written and checked in CI. Company-wide HR and IT policies are not formalised. | `CLAUDE.md`, `.github/workflows/ci.yml` |
| A6 | Cyber insurance? | Not yet | Answered in the commercial pack. | – |

## B. Data

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| B1 | What customer data do you collect? | Yes | Files the plant uploads, records people type, user names and emails, and, only if you set up a live source, readings from equipment. | `docs/security/data-inventory.md`, overview §1 |
| B2 | Do you write to PLCs, MES, CMMS or historians? | Yes | Never. A pilot needs no connection at all. Optional connections only read. | `docs/security/read-only.md`, `services/collector/tests/sources/test_no_writes.py` |
| B3 | Do the files contain sensitive IP? | Yes | PLC exports contain program logic and tag names; manuals may be OEM-confidential. The whole file is stored, in your tenant only. | `packages/jobqueue/src/jobqueue/storage_s3.py`, overview §3 |
| B4 | Do you need personal data? | Partial | Users' names and emails, and names people type into records. The pilot data request says which columns to remove before export. | `docs/pilot/data-request.md` |
| B5 | Where is data hosted? | Yes | Supabase (database and files; region stated in writing before the pilot), Render API in US East (Virginia), Netlify for the web app's code. | `infra/render/render.yaml` |
| B6 | Data flow? | Yes | Browser → Render API → Supabase. Netlify serves the app's code; uploads do not pass through it. | `apps/web/lib/api/client.ts`, overview §3 |
| B7 | Encrypted in transit? | Yes | HTTPS; the collector refuses plain HTTP outside lab mode. | `services/collector/src/collector/config.py` |
| B8 | Encrypted at rest? | Yes | Supabase encrypts the database and files. API keys and invite tokens are stored only as hashes. | [supabase.com/security](https://supabase.com/security), `services/api/src/api/core/auth.py` |
| B9 | Can we bring our own key? | Not yet | Not supported on the pilot stack. | – |
| B10 | How is our data separated from other customers'? | Yes | Postgres row-level security on every tenant table, and a per-tenant file folder. | `db/tests/test_migrations.py`, `packages/store/tests/test_store_repos_db.py` |
| B11 | How long do you keep our data? | Partial | Until the company is deleted. Audit trail, photo and reading retention can be set; not every record type has its own period. | `services/api/src/api/routes/data_lifecycle.py`, `services/api/src/api/routes/data_retention.py` |
| B12 | Can you delete all our data? | Yes | Yes, self-service: a second owner or admin approves, a 7-day hold follows, and a signed certificate is issued. Backups age out on Supabase's schedule. | `services/api/src/api/routes/tenant_admin.py`, `tests/e2e/test_tenant_lifecycle.py` |
| B13 | Can we export our data? | Yes | Yes, self-service: an owner or admin downloads all tables and files. | `packages/store/src/store/tenant_export.py`, `tests/e2e/test_tenant_lifecycle.py` |
| B14 | Do you use our data to train AI models? | Yes | No. We do not train or fine-tune models. The AI provider's API terms apply to what it receives. | `packages/ai/src/ai/core/config.py`, overview §6 |
| B15 | Do you sell or share data? | Yes | No sale. It goes only to the services that run the product and to those you connect. | `docs/security/sub-processors.md`, overview §10 |
| B16 | Is hidden data (location, author) removed from pictures inside documents we upload? | Partial | From JPEG and PNG pictures in .docx, .xlsx and .pptx, and from JPEG pictures stored directly in a PDF. Not from signed or encrypted files, re-compressed or other-format pictures, old .doc/.xls/.ppt, embedded files, the document's own properties, or files stored before the change. | `packages/parser/src/parser/core/documents.py`, overview §1 |

## C. Access control and authentication

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| C1 | How do users sign in? | Yes | Email link or Google, and OpenID Connect single sign-on with Microsoft Entra ID or Google Workspace. | `services/api/src/api/core/auth.py`, `docs/security/sso.md` |
| C2 | SAML SSO with our IdP? | Not yet | Not built for pilots. Settings code exists and has been checked only against a mock identity provider. | – |
| C3 | Is MFA enforced? | Not yet | No factor of our own. Your identity provider's MFA applies when you sign in through it. | – |
| C4 | Role-based access? | Yes | Tenant roles owner / admin / member, plus permissions per API route. | `services/api/src/api/core/auth.py`, `docs/auth.md` |
| C5 | Collector credentials? | Yes | Per-tenant API keys, shown once, stored hashed, revocable. | `services/api/src/api/routes/api_keys.py`, `docs/collector.md` |
| C6 | How do your staff access production data? | Partial | Secrets live only in provider dashboards. Named people are listed in the pilot agreement. No formal access review yet. | `docs/runbooks/deploy-free.md` |
| C7 | Dev or backdoor login? | Yes | None on a deployed service: dev mode exists only when `APP_ENV=dev`. | `services/api/src/api/core/auth.py`, `infra/render/render.yaml` |

## D. Subprocessors and AI

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| D1 | Which subprocessors handle our data? | Yes | Supabase, Render, Netlify, and, if AI is used, OpenAI or Anthropic. Features you turn on (email, chat tools, sign-in) can add others, named in writing first. | `docs/security/sub-processors.md`, overview §10 |
| D2 | What is sent to the AI provider? | Yes | What the feature in use needs. This can include names, PLC logic text, photos (location and camera data removed on upload; what is visible in them goes) and supplier emails. Prompts are not scrubbed. | `packages/ai/src/ai/features`, overview §6 |
| D3 | Does AI decide whether a part is compatible or safe? | Yes | No. Fixed rules with cited sources decide; AI proposes and a person confirms. | `CLAUDE.md`, `packages/rules/src` |
| D4 | Can AI be switched off? | Yes | Yes. A new company starts with it off. An admin turns it on or off for the whole company; while off every AI route and job refuses before anything is sent, and the change is audited. Per person, AI needs the `ai:use` permission. | `services/api/src/api/routes/ai_switch.py`, `tests/e2e/test_ai_off.py` |
| D5 | Are prompts or responses stored? | Partial | The usage log keeps only feature, model, token counts and cost. AI drafts, suggestions and chat questions are saved as your records. | `db/tests/test_migrations.py` |

## E. Application and infrastructure security

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| E1 | Secure development lifecycle? | Partial | Unit, database, end-to-end, contract and import-boundary checks in CI. No formal threat-model sign-off per release. | `.github/workflows/ci.yml`, `tests/security` |
| E2 | Dependency vulnerability scanning? | Yes | Python and npm audits and container image scans, nightly and on dependency changes; an SBOM per release. | `.github/workflows/security.yml` |
| E3 | Untrusted file handling? | Yes | XML via `defusedxml` only; PDFs read as text only; upload size caps. | `tests/security/test_xml_entities.py`, `packages/parser/src/parser/documents/pdf.py`, `services/api/src/api/deps.py` |
| E4 | Rate limits and security headers? | Yes | Per-client limits with a clean 429, and security headers on API responses. | `services/api/src/api/core/rate_limit.py`, `services/api/src/api/core/security.py` |
| E5 | Secrets out of source code? | Yes | Kept in provider dashboards; the collector refuses a config file containing a key. | `docs/runbooks/deploy-free.md`, `services/collector/src/collector/config.py` |
| E6 | Backups and disaster recovery? | Partial | Supabase backups per plan; the API redeploys from the repository. No written RTO or RPO for the pilot stack. | `docs/runbooks/deploy-free.md` |
| E7 | High availability? | Not yet | The pilot runs one API instance on Render's free tier, which sleeps when idle. Paid sizing is agreed before production use. | `infra/render/render.yaml` |

## F. Logging and incidents

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| F1 | What do you log? | Yes | Request id, tenant id, event, status, duration, error code. No tokens, headers, file contents or prompts. | `services/api/src/api/core/logging.py`, `tests/security/test_exposure_and_logs.py` |
| F2 | Audit trail? | Yes | Changes are recorded and can be exported; the collector keeps its own log on your host. | `services/api/src/api/routes/audit.py`, `services/collector/src/collector/audit.py` |
| F3 | Incident response plan? | Partial | A written plan exists; it has not been exercised. The notice window is set in the pilot agreement. | `docs/security/incident-response.md`, `docs/pilot/pilot-agreement-outline.md` |

## G. On-site collector (optional)

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| G1 | Is it required? | Yes | No. Browser upload is enough for a pilot. | `docs/pilot/collector-install.md` |
| G2 | Firewall rules? | Yes | Outbound TCP 443 to the API (or your proxy), plus your own sources if you set them up. No inbound rules. | `docs/security/ot-network-fit.md`, `services/collector/tests/test_no_listener.py` |
| G3 | Privileges? | Yes | A low-privilege service account. | `docs/collector.md` |
| G4 | Can it change our files or equipment? | Yes | No. Files are opened read-only and connectors can only read. | `services/collector/src/collector/scanner.py`, `services/collector/tests/sources/test_no_writes.py` |
| G5 | Updates and removal? | Partial | The collector checks in every minute and a daily task installs the release offered to it, with rollback if the new version does not run or check in. It installs only a release signed with our offline key (Ed25519; the collector holds the public keys in Program Files); a missing or wrong signature, a changed file or an older version is refused, the running version stays and the fleet page says why. Downloads are outbound HTTPS from the same API host and resume after a cut. Your admins can pause a collector's updates and set blocked windows; `enabled = false` in `updater.toml` keeps updates under your change control. Still open, both waiting on the founder: the two release keys are not created (until then every update is refused) and there is no code-signing certificate, so the exe and MSI carry no Authenticode signature. | `services/collector/src/collector/updater.py`, `services/api/src/api/routes/collector_releases.py`, `tests/e2e/test_collector_update.py`, `docs/runbooks/collector-release-keys.md`, `docs/pilot/collector-signing.md` |
