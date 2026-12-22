---
type: object
cluster: plant-model
universe: live
status: verified
verified: 2026-12-20 @ 4e71a511
description: The customer account; every row of data belongs to one tenant and Postgres row-level security enforces it.
entity: db/migrations/0001_core_schema.sql
---

# Tenant

A tenant is the customer company (table `tenant`). People join it through `tenant_member`.

## Why this shape

Isolation is done in the database, not in each query: every tenant table carries `tenant_id` and an RLS policy built on `my_tenant_ids()`, so a forgotten `where` cannot leak data between customers.

## Shape

- `tenant(id, ...)` and `tenant_member(tenant_id, user_id, role)`; role is one of owner, admin, member, viewer.
- `my_tenant_ids()` returns the caller's tenants; every tenant policy is `tenant_id in (select my_tenant_ids())`.
- Code opens a session with `tenant_session(engine, tenant_id, user_id)`; the worker uses `service_session` for cross-tenant jobs.

Citations: `db/migrations/0001_core_schema.sql:10`, `:16`, `:19`, `:24`; `packages/store/src/store/session.py:47`; `packages/store/src/store/tenants.py`; `services/api/src/api/routes/tenants.py:207`

## Leaving (brief 303)

Export and delete read the schema for every table with a `tenant_id` (or `tenant`) column (`packages/store/src/store/tenant_export.py`), so a new table needs no list entry, only a foreign key that cascades. Deletion needs a second admin and a 7-day hold (`db/migrations/0303_tenant_lifecycle.sql`), removes files, and leaves only a signed certificate in `tenant_deletion_log` (`packages/store/src/store/tenant_delete.py`). Data on a collector PC is not reached. Full account: [data-lifecycle.md](../../../docs/security/data-lifecycle.md).

## AI off (briefs 321, 323)

A new company starts with AI off: a trigger on `tenant` writes the row (`db/migrations/0323_ai_off_for_new_companies.sql`). The sample sandbox and the demo seed turn it on (`ai_switch.start_on`); guided setup asks (`apps/web/features/onboarding/ai-step.tsx`). A test that needs a model turns it on for its company.

One row per company in `tenant_ai_setting` (`db/migrations/0321_ai_switch.sql`; `packages/store/src/store/ai_switch.py`). When off, nothing is sent to an AI provider: the guard is `packages/ai/src/ai/core/switch.py`, set up by `services/api/src/api/core/ai_switch.py` and `services/worker/src/worker/deps.py`. A new AI route or job is covered when its client comes from `get_llm` or `deps.llm`, and `tests/e2e/test_ai_off.py` calls every AI route.

## Connected to

- **owns:** plants, lines, machines and every other tenant table
- **joins:** [person-and-role](../plant-model/person-and-role.md) through `tenant_member`
- **looks-like-but-is-not:** an OEM share (`tenant_oem_share`, `0034_oem_portal.sql:170`): a grant of read access across tenants, not a tenant

## If you change this

- **Hits:** every new table (needs `tenant_id` and the policy, enforced by `db/tests`), `packages/store` sessions, API auth, tenant deletion and export (`packages/store/tests/test_tenant_lifecycle_db.py` seeds every tenant table from the schema and fails for one it cannot seed or delete).
- **Does not hit:** the plant or line hierarchy (it hangs under a tenant but does not define it); AI features (they never see the database).

## Points in from outside

- **Supabase** holds the database and Auth: a project change or key rotation breaks sign-in and every tenant read.
- **GitHub Actions secrets** carry the database URL used by `deploy-migrations.yml`.

## Surfaces

| Surface | Role |
|---|---|
| Every API route | reads the tenant from the JWT or API key |
| Supabase Auth | issues the JWT the tenant is read from |
| db/tests | assert RLS on every tenant table |

## See

- Source: [db/migrations/0001_core_schema.sql](../../../db/migrations/0001_core_schema.sql)
- As-built: [docs/auth.md](../../../docs/auth.md)
