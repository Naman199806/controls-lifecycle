# What is stored where

| Data | Where | Who can read it | Kept until |
|---|---|---|---|
| Plants, lines, machines, devices (from L5X / AML / GX exports) | Postgres | members of your company (RLS) | you delete it or the company |
| Original export files, manuals, photos | object storage under your company's prefix | members, through the API | you delete it or the company |
| Live tag samples, machine states, alarms | Postgres | members | the company is deleted |
| The plant PC's own facts (free disk, collector starts, service start setting; [list](data-flow.md)) and open problems | Postgres (`collector_pc`), newest only | members of your company (RLS) | the company is deleted |
| Work orders, spares, incidents, 8D reports, SOPs, PM plans | Postgres | members | the company is deleted |
| LOTO records | Postgres | members; never deleted by members | retention setting, at least 1 year |
| Audit trail | Postgres (`audit_log`, append-only) | members read; nobody edits | retention setting (default 7 years, minimum 1) |
| SSO settings (provider, domain, required) | Postgres (`tenant_sso_config`) | members read; owners/admins write | changed or the company is deleted |
| Export and deletion requests | Postgres (`export_request`, `deletion_request`) | owners/admins | the company is deleted |
| Export zips | object storage (`exports/<id>.zip` under your prefix) | anyone holding the signed link, for 7 days | the company is deleted |
| Proof of deletion | Postgres (`tenant_deletion_log`) | our operators only | kept: it has the company id, name and row counts, no content |
| Collector API keys | Postgres, SHA-256 hash only | nobody can read the key back | revoked |
| CMMS API keys | Supabase Vault (encrypted) or an environment variable on the server | the service role only | integration removed |
| Passwords | Supabase Auth / GoTrue (bcrypt); none when you use SSO | nobody | the user is deleted |
| AI usage | `llm_call_log`: model, token counts, cost, request id. No prompt or answer text | operators | the company is deleted |
| Logs | stdout JSON lines: method, path, status, duration, request id, tenant id | operators | log retention of the host (on-site: yours) |

Logs never contain request bodies, query strings, headers, tokens, keys or file contents
(`tests/security/test_exposure_and_logs.py`). Collector state on the plant PC holds file paths, hashes and
statuses, never file contents (`docs/collector.md`).

Schema: `db/migrations/` (one numbered file per change; RLS for every company table is checked by
`db/tests/test_migrations.py::test_every_tenant_table_has_rls_and_policy`).
