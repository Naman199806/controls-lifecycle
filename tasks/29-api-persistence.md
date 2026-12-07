# 29 API on the database: plant hierarchy, machine ingest, coverage

Implement every endpoint in `tasks/api-contract-v3.md`.

Own: new `services/api/src/api/routes/{plants,machines,storerooms_v3}.py`, new `services/api/src/api/schemas/{plants,machines}.py`,
`services/api/src/api/db.py` (new: engine + per-request tenant session dependency built from the Principal),
the worker job `ingest_into_machine` in `services/worker/src/worker/jobs.py` (add only), tests for all of it,
an e2e scenario `tests/e2e/test_machine_flow.py`. Do NOT edit main.py (list wiring lines), core/, or store package
code (list needed store changes under Integration notes).

- All DB access through `store` repositories inside `tenant_session(principal.tenant_id, principal.user_id)`.
  Service principals (API keys) use their bound tenant.
- DATABASE_URL from settings; when unset, these routes return 503 SERVICE_UNAVAILABLE (other routes unaffected).
- Store errors map through the central handler (STORE_NOT_FOUND -> 404 etc.); add codes to CODE_TO_STATUS via
  Integration notes if missing.
- Tests: use the store package's testcontainers fixtures pattern (skip with reason when Docker is missing; CI has
  Docker). Prove: tenant A cannot list/get tenant B's plants, machines, devices, jobs; pagination; idempotent re-ingest.
- Regenerate contracts/openapi.json and web types.
