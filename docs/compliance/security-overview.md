# Security overview

## Read-only toward the plant
The product never writes to a PLC, robot, HMI, MES or CMMS. The collector reads (OPC UA sessions that can
write are refused, MQTT is subscribe-only) and sends data out over HTTPS. LOTO records and the audit trail
record what people did; nothing controls equipment.

## Tenant isolation
* Every tenant table has Postgres row-level security with a tenant policy; `db/tests/test_migrations.py`
  fails the build when a new table has a `tenant_id` without RLS and a policy.
* API requests run as the signed-in user inside a transaction scoped to their company
  (`store.tenant_session`); the tenant comes only from the verified token, never from request input.
* Cross-tenant tests exist for every module (for this brief: `packages/store/tests/test_audit_db.py`,
  `services/api/tests/test_loto_routes.py::test_other_tenant_sees_nothing`).

## Sign-in and keys
* People: Supabase Auth JWTs (cloud) or GoTrue on the same server (on-site), HS256 or JWKS, expiry,
  audience and issuer checked (`services/api/src/api/core/auth.py`, `docs/auth.md`).
* Machines: collector API keys stored only as SHA-256 hashes, compared in constant time, scoped, revocable.
  A collector key names the lines it serves; for anything else it gets "not found". Changes to its lines are
  audited (`api_key.lines_changed`). Keys made before that open every line until a person ties them.
  Key creation and revocation are in the audit trail (`api_key.created`, `api_key.revoked`).
* HMI view tokens: hashed, bound to one machine, view-only, revocable.

## Logging and the audit trail
* Access logs: method, path, status, duration, request id, tenant. Never bodies, query strings, headers,
  tokens or file contents (security review 2026-12, check 11).
* Audit trail: append-only; see [audit-trail.md](audit-trail.md).

## Input handling
* Untrusted XML through `defusedxml` only; uploads size-capped and held in memory, files in object storage.
* CSV exports neutralise spreadsheet formulas (`'` prefix on `= + - @`).
* Outbound fetches (lifecycle research) are https-only, public addresses only, size- and time-capped.

## AI
Optional. Off on an on-site install unless the site sets `AI_PROVIDER`. Prompts and outputs are not
logged; `llm_call_log` keeps model, token counts and cost only. AI never says a part is compatible or safe.

## Evidence
Security review 2026-12 (`docs/security-review-2026-12.md`) with 22 tests under `tests/security/`.
