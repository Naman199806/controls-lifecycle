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
| How do we get our data out, and how do we delete it? | [retention-and-deletion.md](retention-and-deletion.md) |
| What happens if something goes wrong? | [incident-response.md](incident-response.md) |
| Our standard questionnaire | [questionnaire.md](questionnaire.md) (filled in, each answer cites code or config) |

Two ways to run it:

* **Cloud** (the hosted service): your browsers and the on-site collector talk HTTPS to our API; data is
  stored in one region you choose.
* **On-site** (`deploy/onprem/`): the whole stack runs on one server in your plant. Nothing needs the
  internet; the only optional outbound connection is an AI provider, and AI is off unless you turn it on.
  This is the air-gapped mode.

Related, older documents (brief 101): `docs/compliance/` (audit trail, retention settings, SOC 2 mapping,
IATF/ISO evidence) and the attacker-style review `docs/security-review-2026-12.md` with its tests under
`tests/security/`.
