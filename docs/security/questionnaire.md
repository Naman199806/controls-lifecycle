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
| C1 | SSO? | Yes: Microsoft Entra ID and Google Workspace over OpenID Connect, per company domain. | `services/api/src/api/core/sso.py`, `docs/security/sso.md` |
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
| E4 | Can we get all our data out? | Yes: zip of CSV + JSON + files, signed link valid 24 hours, admins only, audited. | `services/api/src/api/routes/tenant_admin.py`, `services/api/tests/test_tenant_admin_routes.py` |
| E5 | Can we delete everything? | Yes: request with a 7-day hold (cancellable), then every company row is deleted; a proof of deletion stays. | `db/migrations/0044_tenant_admin.sql`, `packages/store/tests/test_tenant_admin_db.py` |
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
