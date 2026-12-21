# Retention, export and deletion

## Retention

| Record | Default | Can be shorter? | Enforced by |
|---|---|---|---|
| Audit trail | 7 years | down to 1 year, never less | `audit_purge_expired` (service role, nightly), `db/migrations/0035_audit.sql` |
| LOTO records | 7 years | down to 1 year | no delete policy for members |
| Readings and photos | see [data-lifecycle.md](data-lifecycle.md) | you set it | nightly jobs |
| Everything else | until you delete it, or the company is deleted | – | – |
| Backups (on-site) | 30 days | your choice | `deploy/onprem/backup.sh` |
| Backups (cloud) | provider point-in-time recovery window | – | Supabase |

The audit trail is append-only in the database itself: nobody can edit a row, and a delete happens only as
part of the retention purge or a whole-company deletion (`docs/compliance/audit-trail.md`).

## Getting your data out, and deleting it

A full export (CSV for every table, Parquet for readings, files and photos, a manifest with checksums, emailed link
valid 7 days) and a company deletion (two admins, 7-day hold, signed certificate) are described in
[data-lifecycle.md](data-lifecycle.md). Operator steps: [runbook-export-delete.md](runbook-export-delete.md).

Code: `services/api/src/api/routes/tenant_admin.py`, `packages/store/src/store/tenant_export.py`,
`packages/store/src/store/tenant_delete.py`.

Tests: `packages/store/tests/test_tenant_lifecycle_db.py`, `tests/e2e/test_tenant_lifecycle.py`.

## Audit trail export

Settings > Security > "Audit trail" downloads the trail as CSV for a date range
(`GET /audit/export.csv?since=&until=`, up to 100,000 rows; `services/api/src/api/routes/audit.py`).
