# 295 IT approves us in a week

Why: the first pilot's IT team will run a security review. 276 gave them documents; this makes the product itself pass the checks they run.

Own: `services/api/src/api/core/security*.py`, `apps/web/next.config.*` headers, `.github/workflows/security*.yml`, `docs/security/asvs.md`.

1. **OWASP ASVS level 2 self-check:** each requirement with pass, partial or n/a and the evidence (test or file). Fix the gaps it finds that fit in this brief.
2. **Hardening:** rate limits per user and per key on sign-in and write routes; strict security headers (CSP without unsafe-inline where possible, HSTS, frame-ancestors); session timeout and re-auth for admin changes.
3. **Audit log export:** every admin and permission change, sign-in and data export, downloadable as CSV and JSON per tenant, with a retention setting.
4. **Scanning in CI:** dependency audit (pip and npm), container image scan and SBOM per release; a high finding fails the build with an allowlist that expires.
5. **Test:** API tests for rate limits, headers and audit entries; the ASVS doc links into the 276 trust page.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere (the 270 reachability check enforces it). Synthetic data only, labelled as sample. Normal PR, report under 200 words.
