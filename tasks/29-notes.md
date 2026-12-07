# 29 notes: everything you need, so you don't have to explore

Read ONLY this file, `tasks/api-contract-v3.md` and `tasks/29-api-persistence.md`. Do not open store or auth
source files; the signatures below are exact.

## store (import from top level: `from store import plants, lines, machines, devices, storeroom, ...`)
```
make_engine(url) -> Engine                      # create ONCE per process (cache by URL), never per request
tenant_session(engine, tenant_id, user_id)      # context manager -> TenantSession; commits on success; RLS applies
plants.create(s, name) -> Plant                 plants.get(s, id)   plants.list(s, cursor=None, limit=None) -> Page[Plant]
lines.create(s, plant_id, name) -> Line         lines.get(s, id)    lines.list(s, plant_id=None, cursor, limit)
machines.create(s, line_id, name, *, criticality=None, downtime_cost_per_hour=None) -> Machine
machines.get(s, id)                             machines.list(s, line_id=None, cursor, limit)
devices.upsert_from_ingest(s, machine_id, document_id, devices: list[parser.Device], *, source=None) -> list[StoredDevice]
devices.get(s, id)                              devices.list_by_machine(s, machine_id, cursor, limit) -> Page[StoredDevice]
storeroom.create(s, name, plant_id=None) -> Storeroom     storeroom.get(s, id)
storeroom.replace_items(s, storeroom_id, items: list[parser.StoreroomItem], *, document_id=None) -> int
storeroom.list(s, storeroom_id, cursor, limit) -> Page[StoredStoreroomItem]   (item.item is the parser StoreroomItem)
Page = {items: list, next_cursor: str | None}.  Errors: StoreNotFound(code STORE_NOT_FOUND) etc. (already mapped by
the central error handler via `.code`; add STORE_NOT_FOUND->404, STORE_INVALID_CURSOR->400, STORE_INVALID_INPUT->422,
STORE_INVALID_TRANSITION->409 to CODE_TO_STATUS in api/core/errors.py if missing: you may edit that one table).
```
`machines.create` lacks oem/model/serial_number/category: you MAY extend that one function with optional keyword
args (columns exist since migration 0002). No other store edits.

## auth (`from api.core.auth import Principal, require`)
```
Depends(require("plant:read")) -> Principal(kind "user"|"service", user_id: str|None, tenant_id: str, scopes)
```
Decision for DB routes: user principals use their user_id. Service principals (API keys) act as the key's creator:
if `user_id` is None, return 403 FORBIDDEN "API key has no owner; create keys via /api-keys" (env legacy keys are
dev-only and cannot use database routes). Do not change auth.py.

## Steps (commit after each; keep each step small)
1. `api/db.py`: `get_engine()` (cached per DATABASE_URL; 503 SERVICE_UNAVAILABLE "Database not configured" when unset)
   and a dependency `tenant_db(principal) -> TenantSession` (yield inside tenant_session). Unit test the 503 path.
2. `routes/plants.py` + `schemas/plants.py`: plants + lines endpoints. Tests.
3. `routes/machines.py` + `schemas/machines.py`: machines, devices, GET /machines/{id}/coverage
   (devices of the machine vs items of all storerooms of its plant via parser.match_installed_base). Tests.
4. `routes/storerooms_v3.py`: POST /plants/{id}/storerooms, PUT /storerooms/{id}/items (parser.import_storeroom_csv). Tests.
5. Worker: add `ingest_into_machine` task to services/worker/src/worker/jobs.py (parse via the same registry logic as
   ingest_file, then devices.upsert_from_ingest inside tenant_session with the job's tenant/user); add the kind to
   jobqueue KINDS (you may edit that tuple) and pass user_id in job params. Route POST /machines/{id}/ingest uses
   jobqueue.submit. Tests (eager dispatcher pattern as in services/api/tests/test_jobs.py).
6. e2e `tests/e2e/test_machine_flow.py` (skip without Docker). Regenerate contracts + web types. Push, open PR with
   wiring lines for main.py.
