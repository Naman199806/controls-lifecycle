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
3. The requester is emailed a signed link (`GET /tenant/exports/{export_id}/download`). It works for 7 days; each
   download is counted and written to the audit trail.
4. Check the zip: row counts in `manifest.json` match `tables/*.csv`, and the checksums match the files. Credential
   hashes and secret references are left out on purpose.
5. Admin confirms in writing that the export is complete **before** step B.

## B. Delete (two admins ask, the worker runs)

1. First admin: Settings > Security > Delete: types the company name and a reason
   (`POST /tenant/deletion-requests`, 201).
2. A second admin approves (`POST /tenant/deletion-requests/{request_id}/approve`). The database starts a
   **7-day hold** from its own clock.
3. Until it runs, any owner or admin can cancel (`POST /tenant/deletion-requests/{request_id}/cancel`).
4. After the hold the hourly job `worker.tenant_delete_due` deletes rows and files and emails the signed certificate
   to both admins. It needs `DELETION_SIGNING_KEY`. By hand, if the job did not run:
   `python scripts/execute_deletions.py` lists what is due, `python scripts/execute_deletions.py --execute` runs it.
5. Operator, same day: check the certificate arrived; if the bucket keeps object versions, confirm the lifecycle rule
   removes them within the backup period.
6. Within **10 business days** confirm to the customer in writing: certificate id and the backup expiry date on it,
   and remind them to uninstall the collector and delete its state folder on each plant PC, which we cannot reach.

## What proves it

* `tenant_deletion_log` keeps the company id and name, who asked and when, when it ran, and rows removed per table
  (no content). It also keeps the signed certificate. Look it up with `store.tenant_admin.deletion_log(session, tenant_id)`.
* A second run of `scripts/execute_deletions.py` shows `no deletion is due` for that company.
* The company's id returns 404 from every API route, and its people can no longer sign in to it.

## If something goes wrong

| Symptom | Do |
|---|---|
| Export stays `pending` over 15 minutes | check the API log for the request id; retry the export once |
| `FAILED` for one company in the script | it is rolled back; fix the error shown, run again (other companies were processed) |
| The customer changes their mind after the job has run | not reversible: restore from a backup into a new company, with the customer's written request |
| A request was made by mistake | cancel it before it runs |

## Tests behind this runbook

`services/api/tests/test_tenant_admin_routes.py`, `tests/e2e/test_tenant_lifecycle.py` and `tests/e2e/test_tenant_admin.py` (export lifecycle, hold, cancel,
admin-only, signed link), `packages/store/tests/test_tenant_admin_db.py` (proof kept, RLS), `packages/store/tests/test_tenant_lifecycle_db.py` (two people, hold, every table),
`tests/security/test_execute_deletions.py` (the operator script).
