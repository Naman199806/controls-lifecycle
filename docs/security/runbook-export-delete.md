# Runbook: export a company's data, then delete it

For the operator, when a customer asks to leave or to erase their data (contract end, pilot end, or a plant IT
request). Every step names the call or command, who does it, and what proves it worked. The calls are covered by
tests (listed at the end), and `tests/security/test_it_pack_docs.py` fails if a step names an endpoint that does not
exist.

Roles: **admin** = an owner or admin of the company; **operator** = us.

## A. Export (admin, any time)

1. Admin: Settings > Security > Export, or `POST /tenant/exports` (202). Members who are not owner or admin get 403.
2. Poll `GET /tenant/exports/{export_id}` until `status` is `ready` (`failed` carries a reason: retry once, then
   escalate with the request id).
3. Download from the signed link in the answer (`GET /tenant/exports/{export_id}/download`). The link works for
   24 hours; each download is counted and written to the audit trail.
4. Check the zip: `manifest.json` row counts match `tables/*.csv` and `tables/*.json`; `files/` holds uploads
   (up to 500 MB, the manifest lists any left out). Credential hashes and secret references are left out on purpose.
5. Admin confirms in writing that the export is complete **before** step B.

## B. Delete (admin asks, operator runs)

1. Admin: Settings > Security > Delete: types the company name and a reason (`POST /tenant/deletion-requests`, 201).
   The database sets a **7-day hold** from its own clock.
2. During the hold any owner or admin can cancel (`POST /tenant/deletion-requests/{request_id}/cancel`). The request
   and a cancel are audited. Nothing is deleted yet; the company keeps working.
3. After the hold, the operator checks what is due (read-only):
   `python scripts/execute_deletions.py`  (needs `DATABASE_URL` for the service role).
4. Operator: confirm the customer's written go-ahead for each listed company, then
   `python scripts/execute_deletions.py --execute`. Each company is deleted in one transaction, audit trail
   included. The output prints the proof id.
5. Operator, same day: remove the company's files from object storage (prefix `tenants/<tenant id>/`) and revoke
   its API keys and SSO configuration at the identity provider (the company's own admins remove the app there).
6. Backups: the company ages out of backups on their schedule (on-site 30 days; cloud: the provider's recovery
   window). Record the date the last backup containing it expires.
7. Within **10 business days** send the customer a written confirmation: company id, request date, execution date,
   proof id, row counts per table (from `tenant_deletion_log`), file removal date, and the backup expiry date.

## What proves it

* `tenant_deletion_log` keeps the company id and name, who asked and when, when it ran, and rows removed per table
  (no content). Look it up with `store.tenant_admin.deletion_log(session, tenant_id)`.
* A second run of `scripts/execute_deletions.py` shows `no deletion is due` for that company.
* The company's id returns 404 from every API route, and its people can no longer sign in to it.

## If something goes wrong

| Symptom | Do |
|---|---|
| Export stays `pending` over 15 minutes | check the API log for the request id; retry the export once |
| `FAILED` for one company in the script | it is rolled back; fix the error shown, run again (other companies were processed) |
| The customer changes their mind after step B.4 | not reversible: restore from a backup into a new company, with the customer's written request |
| A request was made by mistake | cancel it during the hold |

## Tests behind this runbook

`services/api/tests/test_tenant_admin_routes.py` and `tests/e2e/test_tenant_admin.py` (export lifecycle, hold, cancel,
admin-only, signed link), `packages/store/tests/test_tenant_admin_db.py` (execute after hold, proof kept, RLS),
`tests/security/test_execute_deletions.py` (the operator script).
