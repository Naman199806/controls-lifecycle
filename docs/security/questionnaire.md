# Security questionnaire (filled in)

The questions plant IT / OT security teams send us most, answered. Each answer names the code, configuration
or test that makes it true. `tests/e2e/test_tenant_admin.py::test_security_pack_cites_files_that_exist`
fails the build if a file cited here disappears.

## A. Architecture and network

| # | Question | Answer | Evidence |
|---|---|---|---|
| A1 | Can it be hosted on-site, without internet? | Yes. One server runs database, sign-in, API, worker, web. No outbound connection unless AI is turned on. | `deploy/onprem/docker-compose.yml`, `deploy/onprem/README.md` |
| A2 | Which inbound ports must we open? | Cloud: none into the plant. On-site: 443 (and 80 for the redirect) to the server, from your own networks. | `deploy/onprem/Caddyfile`, `docs/collector.md` |
| A3 | Does anything listen on the OT network? | No. The collector listens on no port and connects out over HTTPS only. | `services/collector/src/collector/upload.py`, `services/collector/src/collector/config.py` |
| A4 | Does it support a proxy? | Yes, the collector sends all API traffic through a configured HTTP proxy. | `docs/collector.md` |
| A5 | Data flow diagram? | Yes. | `docs/security/data-flow.md` |

## B. Plant systems (OT)

| # | Question | Answer | Evidence |
|---|---|---|---|
| B1 | Can it write to a PLC, robot or HMI? | No. The OPC UA session has no write or call method, and the collector refuses to run with a user that can write. | `services/collector/src/collector/opcua/readonly.py`, `services/collector/tests/opcua/test_opcua_readonly.py` |
| B2 | Can it publish to our MQTT broker? | No. Subscribe-only client; publish and last-will are disabled; Sparkplug commands refused. | `services/collector/src/collector/mqtt/client.py`, `services/collector/tests/mqtt/test_mqtt_sparkplug.py` |
| B3 | Can it change our CMMS or MES? | No. CMMS clients are read-only (GET; Fiix FindRequest only); MES data arrives as files. | `packages/parser/src/parser/cmms/fiix.py`, `packages/parser/tests/cmms/test_clients.py` |
| B4 | Can it change our plant SQL database? | No. Allow-listed SELECT only, read-only transaction, always rolled back. | `services/collector/src/collector/sql/guard.py`, `services/collector/tests/sql/test_sql_source.py` |
| B5 | Does it modify our project files? | No. Export folders are read; files are never moved or changed. | `services/collector/src/collector/scanner.py` |
| B6 | Does AI ever decide whether a part is safe to install? | No. Fixed rules with cited sources decide; AI proposes and explains. | `packages/rules/`, `CLAUDE.md` |

## C. Identity and access

| # | Question | Answer | Evidence |
|---|---|---|---|
| C1 | SSO? | Yes: Microsoft Entra ID and Google Workspace over OpenID Connect, per company domain. SAML 2.0 and Okta settings exist but have been checked only against a mock identity provider, so treat them as not built until proven with yours. | `services/api/src/api/core/sso.py`, `services/api/src/api/core/sso_metadata.py`, `docs/security/sso.md` |
| C1a | Does a removed person lose access promptly? | Yes: SCIM deprovisioning (Entra ID, Okta) revokes at once on one instance and within 60 seconds on all; the promise is 5 minutes. | `services/api/src/api/routes/scim.py`, `services/api/src/api/core/deprovision.py`, `services/api/tests/core/test_deprovision.py` |
| C2 | Can we force SSO? | Yes: "SSO required" refuses password sessions for your company. It can only be turned on from an SSO session. | `services/api/src/api/core/auth.py`, `services/api/src/api/routes/tenant_admin.py` |
| C3 | How are tokens verified? | Signature (HS256 or JWKS), expiry, audience, issuer; company from `app_metadata` only. | `services/api/src/api/core/auth.py`, `docs/auth.md` |
| C4 | Roles? | Owner, admin, member. Only owners/admins manage members, SSO, export and deletion; enforced in code and again by RLS. | `packages/store/src/store/tenants.py`, `db/migrations/0037_personas.sql` |
| C5 | Machine credentials? | Collector API keys: scoped, revocable, stored as SHA-256 hashes, compared in constant time. | `services/api/src/api/routes/api_keys.py`, `services/api/tests/test_api_keys_routes.py` |
| C6 | Are other companies' data separated? | Postgres row-level security on every company table; every request runs as the signed-in user. | `packages/store/src/store/session.py`, `db/tests/test_migrations.py` |
| C7 | Rate limiting? | Per-client limits on the API; 429 with a code. | `services/api/src/api/core/rate_limit.py` |

## D. Data protection

| # | Question | Answer | Evidence |
|---|---|---|---|
| D1 | What do you store? | See the inventory. | `docs/security/data-inventory.md` |
| D2 | Encryption in transit? | TLS everywhere; HSTS on-site; collector refuses `http://`. | `deploy/onprem/Caddyfile`, `docs/security/encryption.md` |
| D3 | Encryption at rest? | Cloud: provider-managed (AES-256). On-site: your disk encryption. Secrets in Vault or DPAPI; keys hashed. | `services/collector/src/collector/service.py`, `db/migrations/0022_integrations.sql` |
| D4 | Do logs contain our data? | No bodies, queries, headers, tokens or file contents. | `services/api/src/api/core/logging.py`, `tests/security/test_exposure_and_logs.py` |
| D5 | Untrusted files? | XML through `defusedxml` only (no XXE / entity bombs); uploads size-capped. | `tests/security/test_xml_entities.py`, `services/api/src/api/core/settings.py` |
| D6 | CSV injection in exports? | Formula cells are prefixed with `'`. | `packages/store/src/store/tenant_admin.py`, `tests/security/test_csv_export_guard.py` |
| D7 | Sub-processors? | Listed, with region and data. None on-site. | `docs/security/sub-processors.md` |
| D8 | Is AI optional? What is sent? | Optional, off on-site by default. Only the request text; prompts and answers are not stored. | `packages/ai/src/ai/core/config.py`, `tests/e2e/test_compliance.py` |

## E. Audit, retention, export, deletion

| # | Question | Answer | Evidence |
|---|---|---|---|
| E1 | Is there an audit trail? | Yes, append-only in the database: who, what, where, request id. | `db/migrations/0035_audit.sql`, `services/api/src/api/core/audit.py` |
| E2 | Can we export the audit trail? | Yes, CSV by date range. | `services/api/src/api/routes/audit.py` |
| E3 | Retention? | Audit and LOTO: 7 years by default, never under 1 year. | `docs/security/retention-and-deletion.md`, `packages/store/src/store/audit.py` |
| E4 | Can we get all our data out? | Yes: zip of CSV, Parquet, JSON and files with checksums, signed link valid 7 days, admins only, audited. | `services/api/src/api/routes/tenant_admin.py`, `services/api/tests/test_tenant_admin_routes.py` |
| E5 | Can we delete everything? | Yes: one admin asks, a second approves, 7-day hold (cancellable), then every row and file is deleted and a signed certificate is issued. Data still on a plant PC is not reached. | `docs/security/data-lifecycle.md`, `packages/store/tests/test_tenant_lifecycle_db.py` |
| E6 | Backups? | On-site: nightly script, 30 days. Cloud: provider point-in-time recovery. | `deploy/onprem/backup.sh`, `docs/runbooks/deploy.md` |

## F. Secure development and operations

| # | Question | Answer | Evidence |
|---|---|---|---|
| F1 | Security testing? | Attacker-style review with tests that failed before each fix. | `docs/security-review-2026-12.md`, `tests/security/` |
| F2 | Secret scanning? | Every push and PR. | `.github/workflows/secret-scan.yml` |
| F3 | CI? | Unit, database (RLS), e2e and dependency-boundary checks on every PR. | `.github/workflows/ci.yml`, `.importlinter` |
| F4 | Performance at our scale? | Budgets tested on a 500-machine, 50,000-work-order fixture. | `tests/perf/README.md` |
| F5 | Incident response? | Severity levels, timelines, steps. | `docs/security/incident-response.md` |
| F6 | Can we trace one request end to end? | Yes, by `X-Request-ID` across API, worker and logs. | `services/api/src/api/core/request_id.py`, `docs/ARCHITECTURE.md` |

## G. Standard questionnaire, prefilled (SIG Lite style)

Domains follow the Shared Assessments SIG Lite headings so you can paste our answers into your own form. The
**Status** column is *Met* (true today, evidence given) or *Planned* with a date. Where an answer is *Yours* it is
the plant's own control. Nothing is marked Met without a file, test or config you can open.

| # | Domain | Question | Answer | Status | Evidence |
|---|---|---|---|---|---|
| G1 | Risk management | Is there a documented security risk assessment? | Attacker-style review with a test for every finding; reviewed again before each pilot. | Met | `docs/security-review-2026-12.md`, `tests/security/` |
| G2 | Security policy | Written information security policy? | Rules for engineers are in the repository and enforced by review and CI; a standalone policy document for customers is not written yet. | Planned 2027-03-31 | `CLAUDE.md`, `.github/workflows/ci.yml` |
| G3 | Organizational security | Named security owner? | The lead architect owns security decisions; contact through the trust page. | Met | `docs/ARCHITECTURE.md`, `docs/security/incident-response.md` |
| G4 | Asset management | Inventory of data you hold? | Yes, per table and file type, with where and how long. | Met | `docs/security/data-inventory.md` |
| G5 | Human resources | Background checks and training? | Not covered by this pack: company policy. | Planned 2027-03-31 | `docs/compliance/soc2-controls.md` |
| G6 | Physical security | Data-centre controls? | Inherited from the hosting providers listed as sub-processors (cloud); yours on-site. We hold no data centre. | Met (inherited) | `docs/security/sub-processors.md` |
| G7 | Communications / ops | Change management? | Pull request review, CI on every change, additive migrations. | Met | `.github/workflows/ci.yml`, `docs/ARCHITECTURE.md` |
| G8 | Communications / ops | Malware protection for uploads? | Files are parsed, never executed; no antivirus scan of uploads yet. | Planned 2027-03-31 | `tests/security/test_xml_entities.py` |
| G9 | Communications / ops | Logging and monitoring? | JSON logs with request ids, no content; health and readiness endpoints; live self-check page. | Met | `services/api/src/api/core/logging.py`, `services/api/src/api/routes/it_self_check.py` |
| G10 | Communications / ops | Alerting to our SIEM? | Not offered yet; audit trail is exportable as CSV. | Planned 2027-02-28 | `services/api/src/api/routes/audit.py` |
| G11 | Access control | Role-based access, least privilege? | Roles per company, scoped API keys, database row-level security. | Met | `packages/store/src/store/session.py`, `services/api/src/api/routes/api_keys.py` |
| G12 | Access control | MFA? | Through your identity provider when SSO is required (your IdP decides the factors). Not enforced for password sign-in. | Met (via IdP) | `docs/security/sso.md` |
| G13 | Access control | Deprovisioning in a defined time? | 5 minutes after your IdP says so (SCIM). | Met | `services/api/src/api/core/deprovision.py`, `services/api/tests/test_scim_routes.py` |
| G14 | Access control | Privileged access by your staff to our data? | Changes made through the product are audited at the database. A written operator-access policy and a quarterly access review are not in place yet. | Planned 2027-03-31 | `db/migrations/0035_audit.sql` |
| G15 | Application security | Secure development, code review, testing? | Tests first, review, secret scan on every push, import boundaries enforced. | Met | `.github/workflows/secret-scan.yml`, `.importlinter` |
| G16 | Application security | Input validation, injection protection? | Typed models, parameterised SQL, `defusedxml`, CSV formula guard, size limits. | Met | `tests/security/test_csv_export_guard.py`, `tests/security/test_xml_entities.py` |
| G17 | Application security | Independent penetration test? | Not yet; internal attacker-style review only. | Planned 2027-06-30 | `docs/security-review-2026-12.md` |
| G18 | Cryptography | Encryption in transit and at rest, key management? | TLS everywhere; at rest per provider (cloud) or your disk (on-site); keys and secrets never in the repository. | Met | `docs/security/encryption.md`, `.github/workflows/secret-scan.yml` |
| G19 | Incident management | Documented process, customer notification time? | Yes: severities and timelines. | Met | `docs/security/incident-response.md` |
| G20 | Business continuity | Backups, restore tests, recovery objectives? | Backups as in E6; restore steps documented; a scheduled restore drill with recorded timings is not run yet. | Planned 2027-02-28 | `docs/runbooks/deploy.md`, `deploy/onprem/backup.sh` |
| G21 | Compliance | Certifications? | None held. SOC 2 mapping in progress; IEC 62443 and NIST CSF mapping published. | Planned 2027-09-30 | `docs/compliance/soc2-controls.md`, `docs/security/controls-mapping.md` |
| G22 | Privacy | Where is personal data, can people export or erase it? | Names and work emails of your own users only; export and erasure as in E4 and E5. | Met | `docs/security/data-inventory.md`, `docs/security/runbook-export-delete.md` |
| G23 | Privacy | Sub-processors, and notice of changes? | Listed with purpose, data and region; announced before they change. | Met | `docs/security/sub-processors.md` |
| G24 | OT | Will anything be written to our PLCs, HMIs, MES or CMMS? | No. Read-only by construction and tested. | Met | `docs/security/read-only.md`, `services/collector/tests/opcua/test_opcua_readonly.py` |
| G25 | OT | Does anything listen on our OT network? | No: outbound HTTPS only; a test fails if the collector gains a listener. | Met | `services/collector/tests/test_no_listener.py`, `docs/security/ot-network-fit.md` |
| G26 | OT | What must we open on the firewall, and can we check beforehand? | One outbound rule (or one in-plant rule to a relay). The pre-flight tool checks it from the collector host. | Met | `docs/security/ot-network-fit.md`, `docs/security/preflight/README.md` |
| G27 | OT | Is the pre-flight tool signed? | Release signing key not yet created; SHA-256 published until then. | Planned 2027-01-31 | `docs/security/preflight/sign.py` |
