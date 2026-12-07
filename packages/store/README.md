# store

Tenant-scoped persistence over Supabase Postgres, built on SQLAlchemy 2 Core and psycopg3
(synchronous). Row-level security does the tenant isolation; repositories never filter by
`tenant_id`.

## Sessions

```python
from store import make_engine, tenant_session, service_session, plants

engine = make_engine(DATABASE_URL)
with tenant_session(engine, tenant_id, user_id) as s:   # one transaction
    p = plants.create(s, "Plant 1")
```

- `tenant_session` sets `request.jwt.claims` (sub = user id) and `set local role authenticated`.
  This means every query runs under the RLS policies from `db/migrations`. Rows that belong to
  another tenant are invisible, so a cross-tenant foreign key raises `StoreNotFound`.
- `service_session` runs as `service_role` (bypassrls). Use it only for shared-catalog writes
  and for `llm_call_log.record`.

## Repositories

| Module | Functions |
|---|---|
| `plants`, `lines`, `machines` | `create`, `get`, `list` (keyset paginated) |
| `devices` | `upsert_from_ingest` (idempotent by machine + name), `get`, `list_by_machine` |
| `storeroom` | `create`, `get`, `replace_items`, `list` |
| `extractions` | `propose`, `get`, `confirm`, `reject`, `list_pending` (with evidence) |
| `llm_call_log` | `record` (service session; stores metadata only, never prompts) |

`list*` returns `Page(items, next_cursor)`. The limit is 1..500 and defaults to 50. A bad
cursor raises `StoreInvalidCursor`. `extractions.confirm` and `extractions.reject` only
record the review: the caller applies the proposal. Reviewing anything that is not
`proposed` raises `StoreInvalidTransition`.

## Tests

```
pytest packages/store
```

The DB tests need Postgres 16 with pgvector. They use `STORE_TEST_DATABASE_URL` if it is set
(point it at a throwaway database). Otherwise they start `pgvector/pgvector:pg16` with
testcontainers. Without either, they skip and say why. The fixture applies a small Supabase
shim (`auth.uid()`, roles), then migrations 0001-0003.
