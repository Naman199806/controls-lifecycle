# db

One job: numbered, additive SQL migrations and the tests that guard them.

## Reads
- Nothing at runtime. Humans and `deploy/migration_check.py` read `migrations/`.

## Does
Each `migrations/NNNN_name.sql` creates or alters tables, with a tenant RLS policy on every tenant table (`0001_core_schema.sql:24` defines `my_tenant_ids()`). Migrations expand, migrate, contract; never break a running version.

## Writes
Schema in Postgres, applied by the deploy workflow (`.github/workflows/deploy-migrations.yml`).

## May import
Not Python. Only `packages/store` may read or write these tables (see [db/README.md](README.md)).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `db` (`pytest -q db/tests`, parses SQL with `pglast`, asserts RLS on every tenant table).

See also: [map/AGENTS.md](../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
