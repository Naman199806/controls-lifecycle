# Security pack for a plant's IT / OT review

For the people who sign off before a pilot: plant IT, OT security, and the quality or compliance lead.
Every statement points at the code, configuration or test that makes it true, so you can check it instead
of trusting it. If a statement and the code disagree, the code wins and this pack has a bug: tell us.

| Question you will ask | Read |
|---|---|
| What runs where and which way does data move? | [data-flow.md](data-flow.md) |
| What do you store, where, and for how long? | [data-inventory.md](data-inventory.md) |
| Can you write to our PLCs, robots, MES or CMMS? | [read-only.md](read-only.md) (no; and how we prove it) |
| How do our people sign in? Can we force our identity provider? | [sso.md](sso.md) |
| Who else processes our data? | [sub-processors.md](sub-processors.md) |
| Is it encrypted? | [encryption.md](encryption.md) |
| How do we get our data out, and how do we delete it? | [retention-and-deletion.md](retention-and-deletion.md), [data-lifecycle.md](data-lifecycle.md) |
| What happens if something goes wrong? | [incident-response.md](incident-response.md) |
| Our standard questionnaire | [questionnaire.md](questionnaire.md) (filled in, each answer cites code or config; section G is SIG Lite style) |
| Where does it sit on our network, and what do we open? | [ot-network-fit.md](ot-network-fit.md) (Purdue diagrams, firewall rules, read-only accounts) |
| Which IEC 62443 / NIST CSF controls are met? | [controls-mapping.md](controls-mapping.md) (met or planned, with dates) |
| Can we test the collector host before install? | [preflight/README.md](preflight/README.md) |
| How do we get our data out and deleted? | [runbook-export-delete.md](runbook-export-delete.md) |
| Live status of TLS, RLS, audit, backups, collector | [it-review-page.md](it-review-page.md) (page `/it-review`) |
| How does it measure up to OWASP ASVS level 2? | [asvs.md](asvs.md) (self-check: pass, partial or n/a, with the evidence) |

Two ways to run it:

* **Cloud** (the hosted service): your browsers and the on-site collector talk HTTPS to our API; data is
  stored in one region you choose.
* **On-site** (`deploy/onprem/`): the whole stack runs on one server in your plant. Nothing needs the
  internet; the only optional outbound connection is an AI provider, and AI is off unless you turn it on.
  This is the air-gapped mode.

Related, older documents (brief 101): `docs/compliance/` (audit trail, retention settings, SOC 2 mapping,
IATF/ISO evidence) and the attacker-style review `docs/security-review-2026-12.md` with its tests under
`tests/security/`.

## What is true today, and what is not

Anything not true today is marked **Planned** with a date in the document that mentions it. All of them in one place:

| Item | Where | Planned |
|---|---|---|
| Signed pre-flight release (key not yet generated; hash published meanwhile) | [preflight/README.md](preflight/README.md) | 2027-01-31 |
| Dedicated `scim:write` API scope | [sso.md](sso.md) | 2027-01-31 |
| Alerting and log export to a customer SIEM; continuous monitoring | [controls-mapping.md](controls-mapping.md) | 2027-02-28 |
| Scheduled restore drill with recorded timings | [questionnaire.md](questionnaire.md) G20 | 2027-02-28 |
| SAML on the on-site server | [sso.md](sso.md) | 2027-02-28 |
| Upload malware scan; written customer security policy; access review; SBOM | [questionnaire.md](questionnaire.md) G2, G8, G14 | 2027-03-31 |
| SCIM group push and user creation | [sso.md](sso.md) | 2027-04-30 |
| Independent penetration test | [questionnaire.md](questionnaire.md) G17 | 2027-06-30 |
| SOC 2 Type II / ISO 27001 / IEC 62443-4-1 audit | [controls-mapping.md](controls-mapping.md) | 2027-09-30 |
| Persisted queue for `/trust` questionnaire requests (today: a log line the on-call mailbox picks up) | `services/api/src/api/routes/trust.py` | 2027-01-31 |
