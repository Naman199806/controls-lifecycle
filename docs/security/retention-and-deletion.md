# Retention, export and deletion

## Retention

| Record | Default | Can be shorter? | Enforced by |
|---|---|---|---|
| Audit trail | 7 years | down to 1 year, never less | `audit_purge_expired` (service role, nightly), `db/migrations/0035_audit.sql` |
| LOTO records | 7 years | down to 1 year | no delete policy for members |
| Everything else | until you delete it, or the company is deleted | – | – |
| Backups (on-site) | 30 days | your choice | `deploy/onprem/backup.sh` |
| Backups (cloud) | provider point-in-time recovery window | – | Supabase |

The audit trail is append-only in the database itself: nobody can edit a row, and a delete happens only as
part of the retention purge or a whole-company deletion (`docs/compliance/audit-trail.md`).

## Getting your data out (Settings > Security > Export)

An owner or admin asks for a full export (`POST /tenant/exports`). The service builds a zip:

* `tables/<table>.json` and `tables/<table>.csv` for every company table (CSV cells a spreadsheet would run as a
  formula start with `'`),
* `files/` with uploaded files (up to 500 MB; the manifest lists any left out),
* `manifest.json` with row counts and the columns left out on purpose (credential hashes, secret references).

The zip is stored under your company's prefix and offered through a **signed link that expires after 24
hours**. Each download is counted and written to the audit trail. A member who is not an owner or admin cannot
ask for or see exports (`db/migrations/0044_tenant_admin.sql`, RLS `my_admin_tenant_ids()`).

Code: `services/api/src/api/routes/tenant_admin.py`, `packages/store/src/store/tenant_admin.py`.

## Deleting the company (Settings > Security > Delete)

1. An owner or admin types the company name to confirm and gives a reason (`POST /tenant/deletion-requests`).
2. **7-day hold.** The database sets the hold from its own clock; nobody in your company can shorten it, mark
   the request executed, or back-date it (trigger `deletion_request_guard`). Any owner or admin can cancel it
   during the hold. The request, and a cancel, are in the audit trail.
3. After the hold, our operator runs `scripts/execute_deletions.py --execute` (service role), which calls
   `store.tenant_admin.execute_deletion`: every company table is deleted in one transaction, the audit trail
   included. Step by step: [runbook-export-delete.md](runbook-export-delete.md).
4. A **proof of deletion** stays (`tenant_deletion_log`): the company id and name, who asked and when, when it
   ran, and the number of rows removed per table. No content.
5. Stored files under the company prefix are removed from object storage by the operator, and backups age
   out on their normal schedule (30 days on-site by default).

Tests: `packages/store/tests/test_tenant_admin_db.py`, `tests/e2e/test_tenant_admin.py`.

## Audit trail export

Settings > Security > "Audit trail" downloads the trail as CSV for a date range
(`GET /audit/export.csv?since=&until=`, up to 100,000 rows; `services/api/src/api/routes/audit.py`).
