# 276 Pass the plant IT review

Why: every plant pilot goes through an IT and security questionnaire before anyone signs. Have the answers ready and true.

Own: `docs/security/**`, `apps/web/features/it-review/**`, plus fixes the review finds.

1. **Security pack:** data-flow diagram, data inventory (what is stored and where), encryption at rest and in transit, retention and deletion, access model, audit trail, incident response, a vendor questionnaire with prefilled answers (SIG Lite style), and a sub-processor list. Every answer links to code or config that proves it; anything not true today is marked 'planned' with a date.
2. **SSO:** SAML and OIDC sign-in with Entra ID and Okta-compatible metadata (tested against a mock IdP), plus SCIM-style deprovisioning: a removed person loses access within 5 minutes.
3. **Tenant data export and delete:** an admin can export all their data (zip of CSV and JSON) and request deletion, with a tested runbook.
4. **Self-check page** at `/it-review` showing live status: TLS, RLS on, audit on, backups recent, collector outbound-only.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Synthetic data only: no customer files, no real company names or logos. Normal PR, report under 200 words.
