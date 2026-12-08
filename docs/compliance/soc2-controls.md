# SOC 2 control mapping (in progress)

**Status: in progress.** We have not been audited and hold no SOC 2 report. This table shows how the
product and our process map to the Trust Services Criteria today, so a reviewer can see what exists and
what is planned.

| TSC | Control | Status | Evidence |
|---|---|---|---|
| CC6.1 | Logical access: tenant isolation by row-level security on every tenant table | In place | `db/tests/test_migrations.py`, RLS tests per module |
| CC6.1 | Authentication: signed JWTs (exp/aud/iss), hashed API keys, scoped | In place | `services/api/src/api/core/auth.py`, `docs/auth.md` |
| CC6.2 | Access provisioning: invite-only, roles per company, removal audited | In place | Settings > Team; `tenant_member.*` audit rows |
| CC6.3 | Least privilege: route scopes (`plant:read`, `plant:write`, ...) | In place | `ROUTE_SCOPES` |
| CC6.6 | No inbound connection into plant networks; collector is outbound HTTPS only | In place | `docs/collector.md` |
| CC6.7 | Encryption in transit (TLS) | In place | hosting config; on-site Caddy TLS |
| CC6.7 | Encryption at rest | Provider-managed (cloud); customer disk encryption (on-site) | subprocessors |
| CC7.2 | Monitoring: JSON logs with request ids, metrics, alerting | In place | `docs/runbooks/observability.md` |
| CC7.2 | Audit trail of security-relevant actions, append-only | In place (brief 101) | [audit-trail.md](audit-trail.md) |
| CC7.3–7.4 | Incident response procedure | Planned | – |
| CC8.1 | Change management: PR review, CI tests, additive migrations | In place | `.github/workflows/ci.yml`, `docs/ARCHITECTURE.md` |
| CC9.2 | Vendor management | Partly | [subprocessors.md](subprocessors.md) |
| A1.2 | Backups and restore | In place (on-site runbook); cloud: provider PITR | `deploy/onprem/README.md` |
| C1.2 | Disposal: documented tenant deletion | In place | [retention.md](retention.md) |
| P4.2 | Retention settings per company | In place | [retention.md](retention.md) |
| CC1–CC5 | Governance, risk assessment, policies, training | Planned | – |

Next steps: written policies (access, change, incident, vendor), a readiness assessment, then a Type I.
