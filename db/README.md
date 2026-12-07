# Database

Supabase Postgres. Migrations live in `db/migrations/` and are applied in filename order.
Never edit a migration that has shipped; add a new one.

| File | Contents |
|---|---|
| `0001_core_schema.sql` | tenancy, shared catalog, installed base, RLS |
| `0002_machine_first_and_provenance.sql` | machine fields, `machine_profile`, `extraction` + `evidence` (AI proposals), `llm_call_log` |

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
