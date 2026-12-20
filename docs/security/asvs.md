# OWASP ASVS 4.0.3, level 2: self-check

Brief 295. Our own check against the OWASP Application Security Verification Standard, level 2, so a plant IT team can
see where we stand before they run theirs. It is a self-assessment, not a certification and not an independent test
(that is planned: [questionnaire.md](questionnaire.md) G17, 2027-06-30). Each row is **Pass**, **Partial** or **N/A**
and names the code or test that makes it true. If a row and the code disagree, the code wins and this page has a bug.

Rows are grouped the way ASVS groups them (V1 to V14). We list the requirements that matter for this product (a
multi-tenant web app and API that reads plant data and never writes to a plant system), not every one of the 286.
Rows that need something from the customer say so. Everything marked **Partial** has its gap and, where we have one, a date.

## What changed in brief 295

| Gap found | Fix | Evidence |
|---|---|---|
| No HSTS, no CSP, no frame blocking on the API or the web app | Headers on every response, including errors and 429s (no blanket `no-store`, see V8.1.1) | `services/api/src/api/core/security.py`, `apps/web/next.config.security.ts`, `services/api/tests/core/test_security.py`, `apps/web/lib/security-headers.test.ts` |
| One general rate limit, per address | A per-credential limit on every write and a tighter per-address limit on sign-in | `services/api/src/api/core/security.py` (`SecurityRateLimitMiddleware`) |
| Admin changes only needed a valid token | Admin changes and audit exports need a sign-in in the last 15 minutes; sessions end after 12 hours | `services/api/src/api/core/security.py` (`recent_auth`) |
| Audit trail export was CSV only, no sign-ins, no retention control | CSV and JSON per tenant: admin changes, permission changes, sign-ins, data exports; retention setting | `services/api/src/api/core/security_routes.py`, `services/api/src/api/core/security_audit.py` |
| Dependencies and images were not scanned on a schedule, no SBOM | pip and npm audit, image scan, SBOM per release; a high finding fails the build; waivers expire | `.github/workflows/security.yml`, `services/api/src/api/core/security_gate.py`, `.github/security-allowlist.json` |

## V1 Architecture, design and threat modelling

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V1.1.2 | Threat modelling done for design changes | Partial | Attacker-style review of 2026-12 with findings fixed: `docs/security-review-2026-12.md`. No recurring threat-model session yet; planned 2027-03-31. |
| V1.2.1 | Unique low-privilege identities for components | Pass | The collector uses one API key with the ingest scope only: `docs/security/read-only.md`. |
| V1.4.1 | Access control enforced at a trusted layer | Pass | One check on every route: `services/api/src/api/core/permissions.py`, `services/api/src/api/routes/access.py`. |
| V1.5.4 | Untrusted data is validated at the trust boundary | Pass | Every body is a pydantic model; bad input is a 422 with a code: `services/api/src/api/core/errors.py`. |
| V1.14.6 | No unsupported or insecure client technologies | Pass | No plug-ins; `object-src 'none'` in the CSP: `apps/web/next.config.security.ts`. |

## V2 Authentication

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V2.1.1 to V2.1.12 | Password length, composition and breach rules | N/A | We store no passwords. Sign-in is the identity provider's (single sign-on) or Supabase Auth's: `docs/security/sso.md`. Their settings apply. |
| V2.2.1 | Anti-automation on authentication | Pass | Per-address limit on the sign-in route: `services/api/src/api/core/security.py`; test `test_sign_in_route_has_its_own_tighter_limit_per_address` in `services/api/tests/core/test_security.py`. Credential stuffing against the identity provider is limited by the provider. |
| V2.3.1 | Initial secrets are random and expire | Pass | API keys are random and stored as SHA-256 hashes: `services/api/src/api/core/auth.py`, `services/api/tests/test_api_keys_routes.py`. |
| V2.7 / V2.8 | Out-of-band and one-time verifiers | Partial | Multi-factor is the identity provider's. A customer can require it by enforcing single sign-on: `docs/security/sso.md`. Not enforced by us for email sign-in. |
| V2.10.1 | Service credentials are not hard-coded | Pass | Keys come from the environment; the secret scan blocks committed keys: `.github/workflows/secret-scan.yml`. |

## V3 Session management

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V3.2.1 | A new session token on sign-in | Pass | Tokens are issued by the identity provider per sign-in and verified on every request: `services/api/src/api/core/auth.py`. |
| V3.3.1 | Logout invalidates the session | Partial | The web app drops the session; a stolen token stays valid until it expires (set at the identity provider, one hour by default for Supabase). Short lifetime is the control; server-side revocation is planned 2027-03-31. |
| V3.3.2 | Re-authentication after a time limit (L2: 12 hours) | Pass | `recent_auth` refuses a session older than 12 hours (`SECURITY_SESSION_MAX_HOURS`): `services/api/src/api/core/security.py`; test `test_session_older_than_the_maximum_is_refused_even_when_recently_refreshed`. |
| V3.7.1 | Re-authentication before sensitive changes | Pass | Permission, retention and export routes use `fresh_admin_principal` (sign-in within 15 minutes, `SECURITY_REAUTH_MINUTES`): `services/api/src/api/core/security_routes.py`. The web app must send the person to sign in when it sees `X-Reauth-Required: true`. |
| V3.4 | Cookie attributes | N/A | The API uses bearer tokens, not cookies. The web app's session cookie is set by `@supabase/ssr` in `apps/web/proxy.ts`. |

## V4 Access control

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V4.1.1 | Access control enforced on the server | Pass | `services/api/src/api/core/permissions.py`; every route is in `services/api/tests/permission_inventory.json` and tested. |
| V4.1.3 | Least privilege | Pass | Defaults are fixed; an admin can only take permissions away: `docs/permissions.md`. |
| V4.2.1 | No access to another user's data by changing an id | Pass | Row-level security on every tenant table: `db/tests/test_migrations.py`; `docs/security/data-inventory.md`. |
| V4.3.1 | Administrative interfaces need strong authentication | Pass | Admin routes need the admin permission and a recent sign-in: `services/api/src/api/core/security_routes.py`. |

## V5 Validation, sanitization and encoding

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V5.1.3 | Input validated against an allow list | Pass | Pydantic models with `Literal`, bounds and lengths on every route. |
| V5.2.x | Sanitization of untrusted content | Partial | React escapes output. Only two components set raw HTML, both a QR code SVG we generate ourselves from a link (`apps/web/features/teams/scan-view.tsx`, `apps/web/features/teams/teams-settings.tsx`); no person-typed text reaches them. A lint rule that blocks any other use is planned 2027-01-31. |
| V5.3.x | Output encoding and injection | Pass | Parameterized SQL only: `packages/store/src/store`. Spreadsheet formula injection blocked: `tests/security/test_csv_export_guard.py`. |
| V5.5.2 | XML parsed safely (no external entities) | Pass | `defusedxml` only: `tests/security/test_xml_entities.py`. |
| V5.2.6 | Protection against server-side request forgery | Pass | Outbound fetches go through one checked fetcher: `tests/security/test_ssrf_fetcher.py`. |

## V6 Stored cryptography

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V6.1.1 | Sensitive data is classified and protected | Pass | `docs/security/data-inventory.md`, `docs/security/encryption.md`. |
| V6.2.x | Approved algorithms only | Pass | AES-256 at rest by the database host; SHA-256 for key hashes; HS256 or JWKS for tokens, `alg: none` refused: `services/api/tests/core/test_auth_core.py`. |
| V6.4.1 | Secrets live in a secrets manager | Partial | Environment variables on the host; no vault. On-site installs use a protected env file: `docs/security/encryption.md`. |

## V7 Error handling and logging

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V7.1.1 | No credentials or tokens in logs | Pass | `tests/security/test_exposure_and_logs.py`, `services/api/src/api/core/scrub.py`. |
| V7.1.3 | Security events are logged | Pass | Every mutating request is an audit row (who, what, status, request id, address); sign-ins are recorded: `services/api/src/api/core/audit.py`, `services/api/src/api/core/security_routes.py`. |
| V7.2.1 | Logs are protected from tampering | Pass | Append-only audit table (database trigger): `docs/compliance/`, `services/api/src/api/routes/audit.py`. |
| V7.3.x | Logs can be exported and retained | Pass | CSV and JSON export of admin changes, permission changes, sign-ins and data exports, with a retention setting (365 days or more): `services/api/src/api/core/security_routes.py`; tests in `services/api/tests/core/test_security_routes.py`. Failed sign-ins are in the identity provider's log, not ours. |
| V7.4.1 | Generic error messages | Pass | `{detail, error: {code, message, request_id}}`, never a stack trace: `services/api/src/api/core/errors.py`. |

## V8 Data protection

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V8.1.1 | Sensitive data is not cached by shared caches | Partial | Downloads and exports send `Cache-Control: no-store` (`services/api/src/api/routes/audit.py`, `services/api/src/api/core/security_routes.py`). Other API responses carry no cache header: a blanket `no-store` made browsers repeat every CORS preflight and flooded the API in the stack tests. Responses to requests with an `Authorization` header are not stored by shared caches by default. A per-route `private` policy is planned 2027-01-31. |
| V8.3.x | Data minimization and deletion | Pass | `docs/security/retention-and-deletion.md`, `docs/security/runbook-export-delete.md`. |

## V9 Communication

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V9.1.1 | TLS for all connections | Pass | `docs/security/encryption.md`; HSTS with one year and subdomains on API and web: `services/api/src/api/core/security.py`, `apps/web/next.config.security.ts`. |
| V9.2.x | TLS for server-to-server | Pass | The collector uploads over HTTPS only: `docs/security/ot-network-fit.md`. |

## V10 Malicious code

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V10.2.x | No back doors; dependencies checked | Pass | Pip and npm audit on every pull request and nightly; a high finding fails the build and waivers expire after 90 days at most: `.github/workflows/security.yml`, `services/api/tests/core/test_security_gate.py`. |
| V10.3.x | Integrity of deployed code | Partial | Images are built in CI and scanned (`.github/workflows/security.yml`); a CycloneDX SBOM is attached to each release. Image signing is planned 2027-03-31. |
| V10.1 | Upload malware scan | Partial | Uploads are parsed, never executed, and kept out of the web root; no antivirus scan yet. Planned 2027-03-31 (`docs/security/questionnaire.md` G2). |

## V11 Business logic

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V11.1.4 | Anti-automation on business functions | Pass | Per-credential limit on every write (120 a minute, `SECURITY_WRITE_PER_MIN`; the general limiter in `services/api/src/api/core/rate_limit.py` is per address): `services/api/src/api/core/security.py`. The limiter is in memory per instance; a shared store (Redis) is planned 2027-02-28, until then the effective limit is per instance. |
| V11.1.x | Verdicts are deterministic | Pass | Compatibility and safety verdicts come from `packages/rules`; no AI decides: `CLAUDE.md`. |

## V12 Files and resources

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V12.1.1 | Upload size limits | Pass | 25 MB per file, rows and devices capped: `services/api/src/api/deps.py`. |
| V12.3.x | No path traversal or download of arbitrary files | Pass | Files are addressed by document id in object storage, never by path: `docs/ARCHITECTURE.md` section 4. |
| V12.5.x | Downloads carry safe headers | Pass | `nosniff` and `Content-Disposition: attachment` on exports: `services/api/src/api/core/security.py`. |

## V13 API and web service

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V13.1.x | API input validated, schema-checked | Pass | OpenAPI contract is generated and checked in CI: `contracts/openapi.json`. |
| V13.2.x | REST: method and content-type checks | Pass | Unknown method is a 405, wrong media type a 415 or 422, in the standard error shape: `services/api/src/api/core/errors.py`. |
| V13.4.x | GraphQL | N/A | No GraphQL. |

## V14 Configuration

| ID | Requirement | Status | Evidence or gap |
|---|---|---|---|
| V14.2.1 | Components up to date and free of known vulnerabilities | Pass | `.github/workflows/security.yml` (nightly). |
| V14.2.4 | SBOM | Pass | CycloneDX per image, attached to each release: `.github/workflows/security.yml`. |
| V14.3.2 | Debug and stack traces off in production | Pass | `APP_ENV=prod` is the default: `services/api/src/api/core/settings.py`. |
| V14.4.1 | Content-Type on every response | Pass | Every route returns a typed response model or an explicit media type: `services/api/src/api/core/security_routes.py`. |
| V14.4.3 | A Content-Security-Policy on every response | Partial | API: `default-src 'none'; frame-ancestors 'none'`. Web: strict policy without `unsafe-eval`, but `script-src` and `style-src` still allow `'unsafe-inline'` because Next.js bootstrap scripts are inline. Moving to per-request nonces is planned 2027-03-31: `apps/web/next.config.security.ts`. |
| V14.4.4 | `X-Content-Type-Options: nosniff` | Pass | `services/api/src/api/core/security.py`, `apps/web/next.config.security.ts`. |
| V14.4.5 | HSTS | Pass | One year, includeSubDomains, on API and web: `services/api/src/api/core/security.py`, `apps/web/next.config.security.ts`. Preload is not set. |
| V14.4.6 | Referrer-Policy | Pass | `no-referrer` on the API, `strict-origin-when-cross-origin` on the web app. |
| V14.4.7 | Content cannot be embedded in hostile sites | Pass | `frame-ancestors 'none'`; embed panels allow only the origins in their signed token: `services/api/src/api/routes/embed.py`. |
| V14.5.x | HTTP request header validation, CORS allow list | Pass | `CORS_ORIGINS` is an explicit list: `services/api/src/api/core/settings.py`. |

## Summary

Counted from the tables above: every row is Pass, Partial or N/A, and every Partial has its gap written next to it.
The open items, all dated, are also listed in [README.md](README.md). Nothing here claims a certificate we do not hold.

## Settings an operator can change

| Variable | Default | Effect |
|---|---|---|
| `SECURITY_WRITE_PER_MIN` | 120 | Writes per credential per minute (0 turns the limit off; follows `RATE_LIMIT_PER_MIN=0` when that is set) |
| `SECURITY_SIGN_IN_PER_MIN` | 10 | Sign-in events per address per minute |
| `SECURITY_REAUTH_MINUTES` | 15 | How recent a sign-in an admin change needs |
| `SECURITY_SESSION_MAX_HOURS` | 12 | Longest session for admin changes and exports |
| `SECURITY_HSTS` | 1 | Set 0 for plain-HTTP development |
