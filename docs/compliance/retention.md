# Retention, export and deletion

## Retention settings (Settings > Audit trail)
| Record | Default | Minimum | Enforced by |
|---|---|---|---|
| Audit trail | 7 years (2555 days) | 1 year | `audit_purge_expired(tenant)` (service role, nightly: `deploy/onprem/backup.sh` or the cloud job) |
| LOTO records | 7 years | 1 year | kept; members can never delete one (no delete policy) |
| Everything else | until the company deletes it or leaves | – | – |

IATF 16949 7.5.3.2.1 asks for records to be kept for the life of the part plus one calendar year unless the
customer specifies otherwise; set the retention to match your customers' requirements.

## Full company export
Settings > Audit trail > "Export all company data" (`POST /tenant/export`, `plant:write`): a zip with
`tables/<table>.json` for every company table you can see, stored files under `files/` (up to 200 MB,
the manifest lists any that were left out), and `manifest.json` (row counts, dropped columns). Key and token
hashes (`hash`, `token_hash`, `secret_ref`) are never exported. The export itself is recorded in the audit
trail.

## Documented deletion (operator)
1. The company owner asks in writing; we confirm the company name and id.
2. Offer the full export above.
3. Operator, with the service role:
   ```python
   from store import audit, make_engine, service_session
   with service_session(make_engine(DATABASE_URL)) as s:
       removed = audit.delete_tenant(s, TENANT_ID, confirm_name="<exact company name>")
   ```
   The tenant row is deleted and every company table cascades, the audit trail included (its append-only
   trigger allows only a cascade from the tenant delete). `removed` lists the row counts per table; keep it
   as the deletion record (it contains no customer data).
4. Delete the company's files from object storage (prefix = tenant id).
5. Backups age out on their normal schedule (30 days by default).

Tested in `packages/store/tests/test_audit_db.py::test_documented_tenant_deletion_removes_everything` and
step 6 of `tests/e2e/test_compliance.py`.
