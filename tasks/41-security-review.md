# 41 Independent security review (read the code as an attacker)

You did not write this code. Review it skeptically and prove problems with failing tests before fixing.

Scope: tenant isolation (RLS policies in db/migrations, store sessions, API principal -> tenant mapping, jobs and
documents paths), authentication (core/auth.py JWT + API keys + dev mode), uploads (size limits, XML parsing,
CSV parsing, path handling in document stores), secrets in logs, SSRF in the lifecycle fetcher, rate limiting.

Own: `tests/security/**` (new), `docs/security-review-2026-12.md` (new), and minimal fixes anywhere ONLY for
findings you prove with a test (one commit per finding: "security: <finding>").

- For each finding: severity (critical/high/medium/low), how to reproduce, the test that proves it, the fix or the
  reason it is deferred.
- Must check at minimum: dev-mode principal reachable when APP_ENV is unset or misspelled; JWT alg confusion / none;
  API key timing; tenant id taken from client input anywhere; RLS missing on any tenant table (incl. 0003+);
  service_session used on a user request path; document_ref traversal; XML entity expansion on every parser; CSV
  formula injection in exports; SSRF to private IPs/metadata endpoints in UrllibFetcher; logs containing tokens or
  file contents; /metrics and /ready exposure.
- Report goes to docs/security-review-2026-12.md with a summary table. Keep the final chat report under 200 words.
