# 276 Pass the plant IT review

Why: every plant pilot goes through an IT and security questionnaire before anyone signs. Have the answers ready and true.

Own: `docs/security/**`, `apps/web/features/it-review/**`, plus fixes the review finds.

1. **Security pack:** data-flow diagram, data inventory (what is stored and where), encryption at rest and in transit, retention and deletion, access model, audit trail, incident response, a vendor questionnaire with prefilled answers (SIG Lite style), and a sub-processor list. Every answer links to code or config that proves it; anything not true today is marked 'planned' with a date.
2. **SSO:** SAML and OIDC sign-in with Entra ID and Okta-compatible metadata (tested against a mock IdP), plus SCIM-style deprovisioning: a removed person loses access within 5 minutes.
3. **Tenant data export and delete:** an admin can export all their data (zip of CSV and JSON) and request deletion, with a tested runbook.
4. **OT network fit:**
   - one diagram per deployment option on the Purdue model: cloud with outbound-only HTTPS from level 3/3.5, and DMZ relay;
   - the exact firewall rules (hosts, ports, direction);
   - read-only account recipes for Kepware, Ignition, FactoryTalk/Rockwell and Siemens OPC UA servers;
   - a mapping to IEC 62443-3-3 and NIST CSF controls, each marked met or planned.
5. **Pre-flight tool:** a small signed script that plant IT runs on the collector host. It checks outbound reach, TLS inspection, proxy settings, OPC UA endpoint and cert trust, and prints a pass/fail report they can attach to their change ticket. It sends no plant data anywhere.
6. **Trust page:** a public \`/trust\` page with the security summary, sub-processors, and the downloadable pack. The full questionnaire answers are given behind a simple request form.
7. **Self-check page** at `/it-review` showing live status: TLS, RLS on, audit on, backups recent, collector outbound-only.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Synthetic data only: no customer files, no real company names or logos. Normal PR, report under 200 words.
