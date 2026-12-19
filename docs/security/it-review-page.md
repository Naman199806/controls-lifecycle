# The live self-check page (`/it-review`)

Signed-in admins see five checks measured now, each with its proof. Source: `services/api/src/api/routes/it_self_check.py`,
`packages/store/src/store/it_status.py`; page: `apps/web/features/it-review/`.

| Check | Measured by | Unknown when |
|---|---|---|
| TLS | the request arrived over HTTPS (or `X-Forwarded-Proto: https`) | never |
| Row-level security on | every public table with a `tenant_id` column has RLS on (catalog query) | the database cannot be read |
| Audit trail on | the append-only trigger exists and the company has entries in the last 30 days | the database cannot be read |
| Backups recent | `BACKUP_LAST_OK` or the file `BACKUP_LAST_OK_FILE` is younger than 26 h | neither is set (managed backups the app cannot see) |
| Collector outbound-only | the collector source has no listening socket (test) and your connections reported in the last 24 h | the database cannot be read |

A check that cannot be measured says **unknown** with the reason; it is never shown as OK.
