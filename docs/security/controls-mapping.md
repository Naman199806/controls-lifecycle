# Mapping to IEC 62443-3-3 and NIST CSF

Scope: the Racklore service and the on-site collector as a **read-only** component attached to your Level 3 network.
It is not a controller and holds no safety function. **Met** = true today, with the code, config or test that shows it.
**Planned** = not true today; the date is our commitment. **Yours** = the plant's own control; we state what we need
from you. Nothing here is a certification claim: we have not been audited against IEC 62443 (planned, see below).
If a row and the code disagree, the code wins and this table has a bug.

## IEC 62443-3-3 (system requirements, by foundational requirement)

| SR | Requirement (short) | Status | How / evidence |
|---|---|---|---|
| SR 1.1 | Human user identification and authentication | **Met** | Supabase Auth; SSO by Entra ID, Okta, Google; JWT verified on every request. `services/api/src/api/core/auth.py`, [sso.md](sso.md) |
| SR 1.2 | Software process and device identification | **Met** | Collector uses a scoped, revocable API key stored as a hash. `services/api/src/api/routes/api_keys.py` |
| SR 1.3 | Account management | **Met** | Invites, roles, removal; SCIM deprovisioning ends access within 5 minutes. `services/api/src/api/routes/scim.py`, `services/api/src/api/core/deprovision.py` |
| SR 1.5 | Authenticator management | **Met** | No shared passwords; API keys hashed; secrets in Credential Manager. `services/collector/src/collector/service.py` |
| SR 1.7 | Strength of password-based authentication | **Met** (by IdP) | Enforced by your identity provider when SSO is required (C2 in [questionnaire.md](questionnaire.md)) |
| SR 1.13 | Access via untrusted networks | **Met** | TLS (the proxy's default minimum is 1.2); no inbound port to OT. [data-flow.md](data-flow.md) |
| SR 2.1 | Authorization enforcement | **Met** | Roles and scopes in the API, row-level security in the database. `packages/store/src/store/session.py` |
| SR 2.8 | Auditable events | **Met** | Append-only audit trail. `db/migrations/0035_audit.sql` |
| SR 2.9 | Audit storage capacity | **Met** | Retention 1 to 7+ years, export. [retention-and-deletion.md](retention-and-deletion.md) |
| SR 2.12 | Non-repudiation | **Met** | Audit rows carry user, request id, time; cannot be edited. `db/migrations/0035_audit.sql` |
| SR 3.1 | Communication integrity | **Met** | TLS on every external flow. [encryption.md](encryption.md) |
| SR 3.2 | Malicious code protection | **Planned 2027-03-31** | Uploads are parsed, never executed (`tests/security/test_xml_entities.py`); an antivirus scan of uploads is not in place |
| SR 3.5 | Input validation | **Met** | Typed request models, size limits, `defusedxml`. `tests/security/test_xml_entities.py` |
| SR 3.9 | Protection of audit information | **Met** | Update, delete and truncate are blocked by triggers. `db/migrations/0035_audit.sql` |
| SR 4.1 | Information confidentiality | **Met** | Tenant isolation by RLS; encryption in transit and at rest. [encryption.md](encryption.md) |
| SR 4.2 | Information persistence (erasure) | **Met** | Export and 7-day-hold deletion with proof. [runbook-export-delete.md](runbook-export-delete.md) |
| SR 4.3 | Use of cryptography | **Met** | Provider-managed AES-256 at rest; TLS; SHA-256 key hashing. [encryption.md](encryption.md) |
| SR 5.1 | Network segmentation | **Met** | Outbound-only collector; relay option. [ot-network-fit.md](ot-network-fit.md) |
| SR 5.2 | Zone boundary protection | **Met** | The collector opens no listener (`services/collector/tests/test_no_listener.py`); firewall rules published |
| SR 5.3 | General-purpose person-to-person communication restrictions | **Met** | No chat, mail or file-sharing function exists in the collector. `services/collector/tests/test_no_listener.py` |
| SR 6.1 | Audit log accessibility | **Met** | `GET /audit`, CSV export. `services/api/src/api/routes/audit.py` |
| SR 6.2 | Continuous monitoring | **Planned 2027-02-28** | Self-check page and health endpoints today ([/it-review](it-review-page.md)); alerting to your SIEM is not built |
| SR 7.1 | Denial-of-service protection | **Met** | Rate limits, size caps, job queue. `services/api/src/api/core/rate_limit.py` |
| SR 7.3 | Control system backup | **Met** | Nightly on-site backup; provider PITR in cloud. `deploy/onprem/backup.sh` |
| SR 7.4 | Control system recovery | **Met** | Restore runbook. `docs/runbooks/deploy.md` |
| SR 7.6 | Network and security configuration settings | **Met** | Config in files and env, documented; collector refuses `http://` |
| SR 7.7 | Least functionality | **Met** | Read-only by construction: no write, no method call. [read-only.md](read-only.md) |

## NIST Cybersecurity Framework 2.0 (selected, by function)

| Function / category | Status | How / evidence |
|---|---|---|
| GV.OC Organizational context: dependencies | **Met** | Sub-processors listed ([sub-processors.md](sub-processors.md)) |
| GV.SC Supply chain risk | **Planned 2027-03-31** | Dependency boundaries and secret scan exist (`.github/workflows/secret-scan.yml`); SBOM publication does not |
| ID.AM Asset management | **Met** | Data inventory ([data-inventory.md](data-inventory.md)) |
| ID.RA Risk assessment | **Met** | `docs/security-review-2026-12.md`; tests under `tests/security/` |
| PR.AA Identity, authentication, access | **Met** | SSO, SCIM, roles, RLS, scoped keys (see SR 1.x, 2.1). `services/api/src/api/core/auth.py` |
| PR.AT Awareness and training | **Yours** | Plant security training; our docs for admins: [README.md](README.md) |
| PR.DS Data security (rest, transit, deletion) | **Met** | [encryption.md](encryption.md), [runbook-export-delete.md](runbook-export-delete.md) |
| PR.PS Platform security | **Met** | Pinned dependencies, CI, import boundaries. `.github/workflows/ci.yml` |
| PR.IR Infrastructure resilience | **Met** | Backups, health and readiness endpoints, retries and circuit breakers. `docs/ARCHITECTURE.md` |
| DE.CM Continuous monitoring | **Planned 2027-02-28** | See SR 6.2 |
| DE.AE Adverse event analysis | **Met** | Request-id tracing across services. `docs/ARCHITECTURE.md` section 3 |
| RS.MA Incident management | **Met** | [incident-response.md](incident-response.md) |
| RS.CO Incident communication | **Met** | Notification timelines in [incident-response.md](incident-response.md) |
| RC.RP Recovery plan execution | **Met** | `docs/runbooks/deploy.md`, `docs/compliance/` |
| Independent audit / certification (ISO 27001, SOC 2 Type II, IEC 62443-4-1) | **Planned 2027-09-30** | SOC 2 control mapping exists (`docs/compliance/soc2-controls.md`); no report issued yet |
