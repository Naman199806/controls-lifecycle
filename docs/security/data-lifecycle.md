# Data lifecycle: export, delete, retention

What happens to a plant's data at the end of a pilot (brief 303). Sample figures in tests are synthetic.

## Export

An owner or admin chooses **Settings > Security > Export**, or calls `POST /tenant/exports`. A background job
(`services/worker/src/worker/jobs_tenant_export.py`) builds one zip and emails the requester a signed link that
works for **7 days**. The request and every download are in the audit trail.

| In the zip | What it is |
|---|---|
| `tables/<table>.csv` | every company table; cells a spreadsheet would run as a formula start with `'` |
| `tables/<table>.json` | the same, except the reading tables |
| `readings/<table>.parquet` | tag and process readings, per raw value, minute and hour |
| `files/` | uploaded files and photos (earlier export zips are not put inside a new one) |
| `manifest.json` | row count per table, SHA-256 and size per file in the zip, and the columns left out |

Left out on purpose: credential hashes, secret references, signing keys and search indexes.

## Delete

1. An owner or admin asks (`POST /tenant/deletion-requests`), typing the company name.
2. A **second** owner or admin approves (`POST /tenant/deletion-requests/{request_id}/approve`). The database
   refuses the requester, and starts a **7-day hold** from its own clock. Any owner or admin can cancel until it runs.
3. After the hold the hourly job `worker.tenant_delete_due` deletes, in one transaction: every row of every company
   table (partitioned readings, collector keys and the audit trail included) and every stored file under the company's
   prefix. It then counts again. If one row is left, nothing is deleted.
4. Both admins are emailed a **signed deletion certificate**. A copy stays in `tenant_deletion_log`.

A company with only one owner or admin has to add a second one first.

### What the certificate covers, and what it does not

It lists rows per table, files removed, collector keys deauthorised, who asked and approved, and the date the last
backup containing the data expires. It also says what was **not** reached:

* **Data still on a plant PC.** A collector keeps a local buffer and state folder. Its key is deleted, so it can send
  nothing more, but the server cannot wipe that disk. On each collector PC: uninstall the collector, then delete its
  state folder.
* **Sign-in accounts.** Remove the application at your identity provider. Accounts in our sign-in service are not
  deleted by this job.
* **Our own sales records**, which are not part of your company's workspace.
* **Backups** are not edited. A restore from one of them must repeat the deletion before the system is used.
* **Versioned object storage.** If bucket versioning is on, old versions stay until the bucket's lifecycle rule
  removes them. Set that rule to no longer than the backup period.

### Checking a certificate

The signature is Ed25519 over the certificate as JSON with sorted keys and no spaces, UTF-8. The email holds the
certificate, the signature and the public key (both base64). `worker.jobs_tenant_delete.verify(certificate,
signature, public_key)` checks it. Compare the public key with the one we publish to you in writing: a signature
only proves who signed if you know the key.

## Retention

Set per company in **Settings > Security**, and shown to signed-in people on the trust page (`/trust`).

| Data | Default | Range |
|---|---|---|
| Raw readings | 30 days | 1 to 60 days |
| Per-minute values | 395 days | 30 to 800 days |
| Per-hour values | kept | 395 to 3650 days, or kept |
| Photos (floor log, stop reasons, round findings, ticket images) | kept | 30 to 3650 days, or kept |
| Audit trail | 7 years | 1 year or more |

The nightly job `worker.ts_maintenance` removes readings past their limit, in whichever table partition they sit, in
small batches, after building the hourly figures (and minute figures still inside their own limit). A reading can
outlast its limit by up to a day. Readings from imported history files are not removed by this schedule.

Values read over a live connection (OPC UA, MQTT, PLC, historian; tables `connection_value` and,
for values written before they were moved, `connection_signal`) go by the same raw setting,
in the same job, in small batches. For each signal two values can be older than the setting: its newest one (the
machine's state now) and the one in force at the removal line (the hours after it are worked out from it). The line is a
whole hour, so a value can outlast its limit by up to a day and an hour. A source whose clock is known to be wrong is
judged by the corrected time. Stops, counts and KPIs already worked out are not changed: a later rebuild, clock
correction or late backlog stops at the removal line. The hours that had values are kept (hour and connection only). A
"test on one machine" keeps its result; one nobody opened is judged before its values go. Changeovers found from the
product tag are stored once the hour they end in is finished (table `changeover_found`: times, product before and after,
the rule and the few values they came from), and are worked out once more before their values go, so they stay. What is
read from the raw values each time a page opens (the 3D replay of past output) reaches back only as far as the values do,
and the page says so.

`GET /admin/health` shows, per company, the oldest raw reading against the setting and turns red when it is more than
26 hours past it.

The nightly job `worker.tenant_retention` removes photos past their limit. Photos attached as incident evidence are
part of the incident record and are not removed by this setting.

## Operator settings

| Variable | Set on | Use |
|---|---|---|
| `DELETION_SIGNING_KEY` | worker | 32 random bytes, base64. Without it nothing is deleted. Keep it: it identifies our certificates. |
| `BACKUP_RETENTION_DAYS` | worker | backup lifetime written on the certificate (default 30) |
| `EXPORT_LINK_SECRET` | API and worker, same value | signs the export link |
| `PUBLIC_API_URL` | worker | makes the emailed link absolute |

Email needs a real provider configured; the built-in `console` provider only logs.

Code: `packages/store/src/store/tenant_export.py`, `packages/store/src/store/tenant_delete.py`.
Tests: `packages/store/tests/test_tenant_lifecycle_db.py`, `tests/e2e/test_tenant_lifecycle.py`.
