# db

One job: numbered, additive SQL migrations and the tests that guard them.

## Reads
- Nothing at runtime. Humans and `deploy/migration_check.py` read `migrations/`.

## Does
Each `migrations/NNNN_name.sql` creates or alters tables, with a tenant RLS policy on every tenant table (`0001_core_schema.sql:24` defines `my_tenant_ids()`). Migrations expand, migrate, contract; never break a running version.

`0373_one_source.sql` also holds a rule: the views `production_counted` and `downtime_counted` (`security_invoker`) give each line's rows from one source at a time. A column added to `production_run` or `downtime_event` must be added to its view.

## Writes
Schema in Postgres, applied by the deploy workflow (`.github/workflows/deploy-migrations.yml`).

## May import
Not Python. Only `packages/store` may read or write these tables (see [db/README.md](README.md)).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `db` (`pytest -q db/tests`, parses SQL with `pglast`, asserts RLS on every tenant table).

See also: [map/AGENTS.md](../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

`0383_parts_not_read.sql`: parts made while a connection was not read, one row per machine, role and stretch.
