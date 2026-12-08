# Incident response

What we do when a security incident affects, or may affect, your data. On an on-site install you operate the
server; we support you with the same steps and the logs you share with us.

## Severity and timelines

| Severity | Example | We start within | We tell you within |
|---|---|---|---|
| Critical | data of one company visible to another; credential leak; unauthorised access confirmed | 1 hour | 24 hours of confirmation |
| High | a vulnerability that could expose data, no evidence of use | 4 hours | 72 hours |
| Medium / low | hardening finding, no data exposure | next business day | in the release notes |

## Steps

1. **Detect.** Request metrics (error rate, 401/403/429 counts by route) and error reporting with secrets
   scrubbed (`docs/runbooks/observability.md`); reports from customers or researchers.
2. **Contain.** Revoke the affected keys (API keys and HMI tokens are revocable, `services/api/src/api/routes/api_keys.py`);
   rotate `SUPABASE_JWT_SECRET` (signs out every session) and `EXPORT_LINK_SECRET` (kills every export link);
   turn off an integration; take the instance out of rotation (the API is stateless, so others keep serving).
3. **Investigate.** Every request has an `X-Request-ID` that is on every log line, job and AI call log. Find
   one request across API, worker and web by that id (`docs/ARCHITECTURE.md`, section 3). The audit trail
   shows who changed what, from which route, with the request id (`docs/compliance/audit-trail.md`).
4. **Tell you.** The company owners and the security contact you gave us: what happened, which data, what we
   did, what you should do. Data-protection regulators where the law requires it.
5. **Fix and prove.** A fix ships with a test that failed before it (the rule used in
   `docs/security-review-2026-12.md`).
6. **Review.** A written post-incident review within 10 business days, shared with affected customers.

## What helps us help you

* Your security contact and an out-of-hours number, in the pilot agreement.
* Turn on SSO required (Settings > Security) so leaving employees lose access when your IdP disables them.
* For on-site installs: keep the API and proxy logs for at least 30 days.
