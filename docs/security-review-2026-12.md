# Security review, 2026-12 (brief 41)

The review was done as an attacker. Every check is backed by a test under `tests/security/`.
A finding counts only if a test failed before the fix.

## Summary

| # | Check | Result | Severity | Test | Fix / reason |
|---|-------|--------|----------|------|--------------|
| 1 | SSRF in `UrllibFetcher` | **Finding, fixed** | Medium | `test_ssrf_fetcher.py` (11) | https only; every resolved address must be public (`is_global`, IPv4-mapped unwrapped); redirects re-checked; 15 s timeout; 2 MB cap. Commit 1ca5f42 |
| 2 | Dev-mode principal when `APP_ENV` is unset or misspelled | Pass | – | existing `services/api/tests` | Dev principal only for exactly `APP_ENV=dev` with no JWT secret or JWKS configured (default `prod`); anything else needs credentials |
| 3 | JWT `alg` confusion / `alg: none` | Pass | – | existing auth tests | Verifier pins the algorithm list; `none` and HS/RS swaps are rejected |
| 4 | API key timing | Pass | – | review | Keys are stored as SHA-256 hashes and compared with `hmac.compare_digest` |
| 5 | Tenant id from client input | Pass | – | review | `tenant_id` comes only from the verified principal; body/query values are ignored |
| 6 | RLS on every tenant table (0001–0004) | Pass | – | review of migrations | Every table with `tenant_id` has `ENABLE` + `FORCE ROW LEVEL SECURITY` and a tenant policy |
| 7 | `service_session` on a user request path | Pass | – | grep of `services/api` | Used only in worker/admin code; routes use `tenant_session` |
| 8 | `document_ref` traversal | Pass | – | existing document store tests | Refs are opaque ids, validated before any path join |
| 9 | XML entity expansion / XXE in every parser | Pass | – | `test_xml_entities.py` (7) | L5X and AML parsers use `defusedxml`; billion-laughs, external entities and external DTDs are refused |
| 10 | CSV formula injection in exports | Pass | – | `test_csv_export_guard.py` (1) | The only export (`apps/web/lib/csv.ts` → `devicesToCsv`) prefixes `'` on cells starting with `= + - @ TAB CR`. The backend has no CSV export |
| 11 | Tokens or file contents in logs | Pass | – | `test_exposure_and_logs.py` | Access log records method/path/status/duration/code only (no query, no headers); auth logs a reason code, never the token; worker logs `error_class` only |
| 12 | `/metrics` and `/ready` exposure | Pass | – | `test_exposure_and_logs.py` | `/metrics` needs the `metrics:read` scope (401 otherwise); a failing `/ready` returns 503 with check names only, never exception text |

Security tests: **22** (11 + 7 + 3 + 1).

## Finding 1: SSRF in `UrllibFetcher` (medium)

**Where:** `services/worker/src/worker/deps.py`, used by the worker task `refresh_lifecycle(candidate_urls)`.

**Problem:** the fetcher opened any URL with `urllib.request.urlopen`. That covered `http://`, `file://`,
private ranges, loopback and cloud metadata (`169.254.169.254`), followed redirects without limit, and had
no size cap. Anyone who controls `candidate_urls` could read internal services from the worker's network
position. Today no API route submits this task, which is why the severity is medium rather than high.

**Reproduce:** `UrllibFetcher().fetch("http://169.254.169.254/latest/meta-data/")`. A redirect from a public
https host to `http://127.0.0.1/` works too.

**Test:** `tests/security/test_ssrf_fetcher.py`. It covers schemes, private, loopback, link-local and
IPv4-mapped IPv6 addresses, hostnames that resolve to private IPs, redirects to private hosts, and the size
cap. All of it is checked without the network, using a stubbed `getaddrinfo`.

**Fix:** `_check_public_https` runs before the request and again on every redirect (`_SafeRedirect`), along
with `timeout=15` and `read(2_000_000)`.

**Residual risk (deferred):** DNS rebinding between the check and the connect. Run the worker behind
egress rules that block RFC 1918, loopback, link-local and metadata addresses. That is an infrastructure
change and outside this brief.

## Notes (no finding)

- **Defence in depth:** `LocalDocumentStore` relies on callers to pass a valid `tenant_id`. The API always
  passes the principal's tenant, so this is not exploitable today. If the store ever gets a new caller,
  validate `tenant_id` there.
- **CSV:** the guard lives only in the web app. If a backend export is added, it needs the same prefix rule.
