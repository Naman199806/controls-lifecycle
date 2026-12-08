# Vendor security questionnaire (SIG Lite style)

Answers to the questions plant IT and OT security teams ask most often. Each answer points to
evidence in this repository or to a provider's published security page. **"Not yet"** means not
in place today; we say what we do instead and whether it is planned. Details:
`docs/pilot/security-overview.md` (cited below as "overview §n").

Status key: **Yes** / **Partial** / **Not yet**.

## A. Company and compliance

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| A1 | Do you hold a SOC 2 Type II report? | Not yet | **Planned.** No SOC 2 audit has been done and we make no SOC 2 claim. In its place we share these documents, the code-level evidence and the security test suite. | this document |
| A2 | ISO 27001 certified? | Not yet | Not certified; not planned before SOC 2. | – |
| A3 | IEC 62443 assessment? | Not yet | No formal assessment. The product reads exported files only and never connects to control systems; the optional collector has no inbound ports and no industrial protocols. | overview §2 |
| A4 | Third-party penetration test? | Not yet | Planned, not yet scheduled. An internal attacker-style review with regression tests was done in 2026-12. | `docs/security-review-2026-12.md`, `tests/security/` |
| A5 | Written security policies? | Partial | Engineering rules are written and enforced in CI (read-only to plant systems, safe XML parsing, no AI in verdicts, tenant isolation tests). Company-wide HR/IT policies are not yet formalised. | `CLAUDE.md`, `docs/ARCHITECTURE.md`, `.github/workflows/ci.yml` |
| A6 | Cyber insurance? | To confirm | Answered in the commercial pack. | – |

## B. Data

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| B1 | What customer data do you collect? | Yes | Only files the plant chooses to upload: asset / equipment lists, PLC project exports, OEM manuals (PDF), nameplate photos, storeroom lists, work-order history. Plus user email for sign-in. No live process data. | overview §1, `data-request.md` |
| B2 | Do you connect to PLCs, MES, CMMS (Maximo, SAP, Fiix) or historians? | Yes (never) | No. A person exports a file and uploads it. We have no client for any of those systems. | overview §2 |
| B3 | Do the files contain sensitive IP? | Yes | PLC exports contain program logic and tag names; manuals may be OEM-confidential. The whole file is stored, in your tenant only. You choose what to upload. | overview §3 |
| B4 | Do you need personal data? | Yes (no) | No. `data-request.md` tells you which columns to remove (names, emails, phone numbers, free-text comments that mention people) before export. User emails are kept only for sign-in. | `data-request.md` |
| B5 | Where is data hosted? | Yes | Supabase (Postgres and file storage; region stated in writing before the pilot), Render API in US East (Virginia), Netlify for the web app's code. | overview §3, `infra/render/render.yaml` |
| B6 | Data flow? | Yes | Browser → Netlify (app code) → Render API → Supabase Postgres / Storage. Uploaded data goes from the browser straight to the API, not through Netlify. | overview §3 |
| B7 | Encrypted in transit? | Yes | HTTPS on every hop; the collector refuses plain HTTP outside lab mode and verifies certificates. | overview §4 |
| B8 | Encrypted at rest? | Yes | Supabase encrypts the database and storage at rest. API keys and invite tokens are stored only as SHA-256 hashes. | overview §4, [supabase.com/security](https://supabase.com/security) |
| B9 | Can we bring our own key? | Not yet | Not supported on the pilot stack. | – |
| B10 | How is our data separated from other customers'? | Yes | Postgres row-level security on every tenant table, enforced by the database for every request and tested on every change. Files sit under a per-tenant folder that code cannot leave. | overview §5 |
| B11 | How long do you keep our data? | Partial | For the pilot's duration, then deleted (B12). Job status is held in memory only. No configurable retention period yet. | overview §9 |
| B12 | Can you delete all our data? | Yes | Yes, at the end of the pilot or on request: all tenant rows and files deleted, keys revoked, written confirmation within 10 business days. Backups age out on Supabase's schedule; we give you the date. Run by us; no self-service button yet. | overview §9 |
| B13 | Can we export our data? | Partial | The installed base and risk report export to CSV, Excel and PDF from the web app. Original files can be returned on request. | `services/api/src/api/reports/`, `docs/pilot/sample/` |
| B14 | Do you use our data to train AI models? | Yes (never) | No. We do not train or fine-tune models, and OpenAI's API terms exclude API data from training unless the customer opts in; we have not. | overview §6 |
| B15 | Do you sell or share data? | Yes (never) | No. Only the subprocessors in D1 handle it, to run the service. | – |

## C. Access control and authentication

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| C1 | How do users sign in? | Yes | Supabase Auth: email magic link or Google sign-in. The API verifies signature, expiry, audience and issuer, and pins the algorithm. | `services/api/src/api/core/auth.py`, `docs/auth.md` |
| C2 | SAML SSO with our IdP? | Not yet | Not built. | – |
| C3 | Is MFA enforced? | Not yet | Inherited from Google Workspace if you sign in with it; we do not enforce our own factor yet. | – |
| C4 | Role-based access? | Yes | Tenant roles owner / admin / member, plus one required scope per API route. | `ROUTE_SCOPES` in `services/api/src/api/core/auth.py` |
| C5 | Collector credentials? | Yes | Per-tenant API keys, shown once, stored hashed, scoped to `ingest:write`, revocable; never in the config file. | `services/api/src/api/routes/api_keys.py`, `docs/collector.md` |
| C6 | How do your staff access production data? | Partial | Secrets live only in the Render, Netlify and Supabase dashboards. The named people with access are listed in the pilot agreement. No formal access review yet. | `docs/runbooks/deploy-free.md` |
| C7 | Dev or backdoor login? | Yes (none) | Dev mode exists only when `APP_ENV=dev`; the pilot stack runs `staging`. | `infra/render/render.yaml`, `services/api/src/api/core/auth.py` |

## D. Subprocessors and AI

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| D1 | Which subprocessors handle our data? | Yes | **Supabase** (database, file storage, sign-in), **Render** (API and jobs), **Netlify** (web app code), **OpenAI** (AI features, optional). Security pages: [Supabase](https://supabase.com/security), [Render](https://render.com/security), [Netlify](https://www.netlify.com/security/), [OpenAI](https://openai.com/security-and-privacy/). We tell you before adding or changing one. | overview §10 |
| D2 | What is sent to the AI provider? | Yes | Only what an AI feature needs: asset-list rows the rules could not read (description, manufacturer, model, category), manual lines the rules could not read, a nameplate photo, a copilot question with the facts it looks up, migration-plan inputs. Never whole files. | overview §6 |
| D3 | Does AI decide whether a part is compatible or safe? | Yes (never) | No. Fixed rules with cited sources decide. AI proposes, labelled "AI suggestion · needs review", and a person confirms it in the review queue. | `packages/rules/`, overview §6 |
| D4 | Can AI be switched off? | Partial | Yes for the whole pilot: we run it with no AI provider configured, and nothing is sent. Per-user switch-off via the `ai:use` scope covers nameplate, copilot and migration plan, but not yet asset clean-up or the manual reader. No self-service tenant switch yet. | overview §6 |
| D5 | Are prompts or responses stored? | Yes (not stored) | No. Feature, model, token counts and cost only. | `db/tests/test_migrations.py` |

## E. Application and infrastructure security

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| E1 | Secure development lifecycle? | Partial | Every change runs unit, database (RLS), end-to-end, contract and import-boundary checks; security regressions have tests. No formal threat-model sign-off per release. | `.github/workflows/ci.yml`, `tests/security/` |
| E2 | Dependency vulnerability scanning? | Not yet | Planned in CI. | – |
| E3 | Untrusted file handling? | Yes | XML via `defusedxml` only; PDFs read as text only (no JavaScript, no embedded files run); upload size caps (25 MB) enforced while streaming. | `tests/security/test_xml_entities.py`, `packages/parser/src/parser/documents/pdf.py`, `services/api/src/api/deps.py` |
| E4 | Rate limits? | Yes | Per client, clean 429. Background jobs are capped (16 at once) and fail cleanly beyond that. | `services/api/src/api/core/rate_limit.py`, `docs/runbooks/deploy-free.md` |
| E5 | Secrets out of source code? | Yes | Only in provider dashboards; the collector refuses a config file containing a key. | `docs/runbooks/deploy-free.md`, `services/collector/src/collector/config.py` |
| E6 | Backups and disaster recovery? | Partial | Supabase backups per plan; the API redeploys from the repository. No tested DR exercise or written RTO / RPO. | overview §9 |
| E7 | High availability? | Not yet | The pilot runs one API instance on Render's free tier; it sleeps after 15 idle minutes and takes about a minute to wake. Paid sizing is agreed before production use. | `docs/runbooks/deploy-free.md` |

## F. Logging and incidents

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| F1 | What do you log? | Yes | Request id, tenant id, event, status, duration, error code. No tokens, headers, query strings, file contents or prompts. | `services/api/src/api/core/logging.py`, `tests/security/test_exposure_and_logs.py` |
| F2 | Audit trail on our side? | Yes | The collector, if used, keeps a local audit log of every file it sent or skipped. | `services/collector/src/collector/audit.py` |
| F3 | Incident response plan? | Not yet | No written plan yet (planned with SOC 2). For the pilot, we notify your named security contact within the window set in the pilot agreement (we propose 72 hours). | `pilot-agreement-outline.md` |

## G. On-site collector (optional)

| # | Question | Status | Answer | Evidence |
|---|---|---|---|---|
| G1 | Is it required? | Yes (no) | No. Browser upload is enough for a pilot. The collector suits plants that want PLC exports picked up from a folder. | `collector-install.md` |
| G2 | Firewall rules? | Yes | Outbound TCP 443 to the API (or your proxy). No inbound rules. | `collector-install.md` |
| G3 | Privileges? | Yes | A low-privilege service account: read on export folders, modify on its own state folder. | `docs/collector.md` |
| G4 | Can it change our files? | Yes (never) | It opens files read-only and never moves or deletes them. | `services/collector/src/collector/scanner.py` |
| G5 | Updates and removal? | Partial | Replace the exe and restart; uninstall the service to remove. No auto-update (so changes go through your change control). Not code-signed yet. | `collector-install.md` |
