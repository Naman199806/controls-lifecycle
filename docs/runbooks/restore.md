# Restore runbook: backup, restore, prove it

Brief 287. A backup nobody has restored is a hope. The drill dumps a database, restores it into a scratch database, and compares
the row count and an order-independent checksum of **every table in `public`**. It runs every night (`deploy-restore-drill`,
02:23 UTC) against staging, and on every PR that changes the script against a freshly migrated, seeded sample (synthetic data).
It only ever reads the source.

## What is backed up

| Piece | How | Restored by |
|---|---|---|
| Postgres, schema `public` | Supabase daily backups (point-in-time on paid plans) plus the nightly `pg_dump -Fc` the drill takes | steps below |
| Supabase `auth` schema | Supabase's own backups only. Our dump holds just the user ids the `public` tables point at | Supabase dashboard |
| Documents (uploads, photos, manuals) | Supabase Storage / the on-prem `documents-*.tar.gz` from `deploy/onprem/backup.sh` | storage restore or `tar -xzf` |
| On-prem install | `deploy/onprem/backup.sh` nightly, see `deploy/onprem/README.md` "Restore" | that README |

## The drill, step by step

Needs `pg_dump` and `pg_restore` (Postgres 16 client) and a server where a scratch database may be created.

```sh
python deploy/restore_drill.py \
  --source-url "$STAGING_DATABASE_URL" \
  --scratch-admin-url postgresql://postgres:<pw>@localhost:5432/postgres \
  --dump-dir backups            # optional: keep the dump file
```

1. Opens one **repeatable-read, read-only** transaction on the source and records the row count and md5 of every table in it.
2. In the same snapshot (`pg_export_snapshot`) runs `pg_dump --format=custom --schema=public --no-owner --no-privileges`. Stats and dump therefore describe the same instant even while the app writes.
3. Creates `restore_drill_<timestamp>` (the script refuses any other name, and refuses the source itself).
4. Loads the Supabase stand-in (`infra/migrate/supabase_shim.sql`) with the source's user ids, then `pg_restore --exit-on-error`.
5. Recomputes the count and checksum per table on the restored copy and compares. Any difference prints the table and exits 1.
6. Drops the scratch database. The report (timings and non-empty tables) goes to the workflow summary.

## To restore for real

1. Stop writes (scale the API to zero, or set the plant to read-only).
2. Take a fresh dump of whatever is left, in case it is needed: `pg_dump -Fc --schema=public "$DATABASE_URL" -f before-restore.dump`.
3. Create an empty database, load the stand-in only if it is not Supabase, then `pg_restore --no-owner --no-privileges --dbname <new db> <dump>`.
4. Run the drill's compare against it (or `deploy/restore_drill.py` with the new database as source) and run `python deploy/staging_smoke.py` against an API pointed at it.
5. Switch `DATABASE_URL` on the API (and worker) to the restored database, then lift the stop from step 1.
6. Write an incident note: what was lost between the dump time and the failure.

## How long it took

| Run | Data | Dump | Restore | Compare | Whole drill |
|---|---|---|---|---|---|
| 2026-12-19, developer laptop (Windows, bundled Postgres 16) | 274 load seed at scale 0.1: 297 tables, 740,851 rows, 26.9 MB dump | 22.9 s | 45.9 s | 20.4 s | **93 s** |

Result: PASS, every table matched on rows and checksum. The nightly job writes its own timings to the run summary: add a row here
after the first run against staging and again every quarter, or when the dump passes 1 GB. The restore step grows roughly in line with
dump size; if the whole drill passes 20 minutes, move the compare to a sampled checksum and tell the lead.

## If the drill fails

- **`pg_dump` version mismatch:** install the client that matches the server (the workflow adds `postgresql-client-16`).
- **Row count differs:** the restore dropped rows. Treat the dump as unusable, take another, and open an incident. Do not rely on the backup until a drill passes.
- **Checksum differs, counts match:** a type or extension changed value on the round trip (for example vector precision). Name the table in the incident.
- **`pg_restore` error:** read the last line it printed; most often a missing extension (`vector`, `pgcrypto`) on the scratch server.
- **Nightly job skipped:** `STAGING_DATABASE_URL` is not set, so it drilled the sample instead. Set the repository secret.
