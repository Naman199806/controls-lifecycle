# Compliance pack (brief 101)

For plant IT, security reviewers and quality managers. Each page is short and points at the code or test
that backs it.

| Page | For | What it answers |
|---|---|---|
| [security-overview.md](security-overview.md) | IT / security review | How tenants are isolated, how people sign in, what is logged, what never happens |
| [data-flow.md](data-flow.md) | IT / security review | Where plant data goes, cloud and on-site, and what leaves the plant |
| [subprocessors.md](subprocessors.md) | Procurement / DPO | Who processes data for the cloud service; on-site has none |
| [retention.md](retention.md) | DPO / quality | How long records are kept, tenant export, documented deletion |
| [soc2-controls.md](soc2-controls.md) | Security review | SOC 2 Trust Services Criteria mapping (**in progress**, no report yet) |
| [iatf-iso-evidence.md](iatf-iso-evidence.md) | Quality manager / auditor | Which records are evidence for which IATF 16949 / ISO 9001 clause |
| [audit-trail.md](audit-trail.md) | Quality / IT | What the audit trail records, how to search and export it, why it cannot be edited |
| [loto.md](loto.md) | Maintenance / EHS | The digital lockout/tagout log and what it does not do |
| [../../deploy/onprem/README.md](../../deploy/onprem/README.md) | Plant IT | Single-server on-site install, backups, upgrades |

Product rules that hold everywhere: read-only toward PLCs, robots, HMIs, MES and CMMS; AI proposes and
cites, a person confirms, fixed rules decide; no LLM call decides whether a part is safe to install.
