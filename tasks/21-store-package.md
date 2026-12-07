# 21 Persistence: `packages/store` (repositories over Postgres with tenant RLS)

Goal: one place that reads/writes the database. Services call repositories; nothing else writes SQL.

Own: `packages/store/**` (new: pyproject, src/store/, tests, README), `db/migrations/0003_*.sql` only if
a column is genuinely missing (explain why in the PR).

Decisions
- SQLAlchemy 2.x Core (not ORM) + psycopg 3. Async not required yet; keep functions sync and small.
- Tenant safety: every repository call runs inside `tenant_session(tenant_id, user_id)` which opens a
  transaction and sets `request.jwt.claims` (set_config, local to the transaction) so Supabase RLS
  applies. Repositories never accept a tenant_id argument to filter by hand; RLS does it.
- Service-role operations (catalog writes, llm_call_log) go through an explicit `service_session()`.

Repositories (input/output = parser.core.Device and plain dataclasses, no SQLAlchemy objects leak)
- plants/lines/machines: create, list (cursor pagination), get.
- devices: upsert_from_ingest(machine_id, document_id, devices) (idempotent by machine + name),
  list_by_machine, get.
- storeroom: replace_items(storeroom_id, items), list.
- extractions: propose(...), confirm(id, reviewer), reject(id, reviewer), list_pending (+ evidence).
- llm_call_log: record(...).

Tests
- Use testcontainers (postgres:16) when Docker is available; otherwise skip with a clear reason. Apply
  0001-0003 migrations, create two tenants, prove tenant A cannot read tenant B through every repository.
- Pagination, idempotent upsert, confirm/reject transitions.
- Add `store` to `.importlinter` under Integration notes (layer: services -> store -> parser; ai must not
  import store).
