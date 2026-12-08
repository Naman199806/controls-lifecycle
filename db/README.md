# Database

Supabase Postgres. Migrations live in `db/migrations/` and are applied in filename order.
Never edit a migration that has shipped; add a new one.

| File | Contents |
|---|---|
| `0001_core_schema.sql` | tenancy, shared catalog, installed base, RLS |
| `0002_machine_first_and_provenance.sql` | machine fields, `machine_profile`, `extraction` + `evidence` (AI proposals), `llm_call_log` |
| `0003_store_support.sql` | store helpers and indexes |
| `0004_api_keys.sql` | hashed API keys |
| `0005_web_page_source.sql` | web page sources for lifecycle research |
| `0006_document_storage.sql` | stored documents |
| `0007_tenant_invites.sql` | tenant invites |
| `0008_advisor_fixes.sql` | Supabase advisor fixes, FK indexes |
| `0009_gxworks_sources.sql` | GX Works CSV as a device/document source |
| `0010_keyset_pagination_indexes.sql` | keyset pagination indexes |
| `0011_work_orders.sql` | CMMS work-order imports and matches (read-only import) |
| `0012_walkdowns.sql` | walkdowns and observations (never overwrite PLC data) |
| `0013_fk_indexes_wave12.sql` | covering indexes for 0011/0012 foreign keys |
| `0014_alerts.sql` | alerts, read receipts, digest preferences and sends |
| `0015_all_equipment.sql` | all-equipment taxonomy (data/taxonomy/equipment.yml) |
| `0016_asset_register.sql` | asset register imports, machine external ids and hierarchy |

## Apply with the Supabase CLI

The CLI expects migrations in `supabase/migrations/`. Either symlink/copy `db/migrations/*.sql`
there, or point the CLI at it from the repo root:

```bash
supabase init                         # once
cp db/migrations/*.sql supabase/migrations/
supabase start                        # local stack
supabase db reset                     # applies all migrations to local
supabase link --project-ref <ref>     # remote project
supabase db push                      # applies pending migrations to remote
```

Note: the Supabase CLI wants timestamp-style names (`<version>_name.sql`); `0001`/`0002`
prefixes work as versions and sort correctly.

## Design notes

- `extraction` rows are proposals. `status = 'confirmed'` requires `target_id`, `reviewed_by`
  and `reviewed_at` (enforced by a check constraint). Nothing AI-derived should be trusted
  until confirmed by a person.
- `evidence` carries its own `tenant_id` so RLS can be evaluated without a join.
- `llm_call_log` is insert-only through the service role; tenants can read their own rows.
  It stores usage and cost only, never prompt or response text.
- `machine_profile` is shared and read-only to tenants, like `catalog_part`; `source_url` is required.

## Tests

```bash
py -3.12 -m venv .venv && .venv/Scripts/activate
pip install -r db/tests/requirements.txt
pytest db/tests
```

The tests parse the SQL with `pglast` and check that every table with a `tenant_id` has RLS
enabled and a policy. No live database is needed.
