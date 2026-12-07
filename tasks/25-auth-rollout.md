# 25 Auth rollout: every route behind core/auth

Own: `services/api/src/api/deps.py` (auth part only), `services/api/src/api/routes/*.py` (dependency lines only),
`services/api/src/api/core/auth.py`, `services/api/src/api/core/settings.py` (auth settings),
`services/api/tests/**` (fixtures + new auth tests). No business-logic changes.

- Replace `check_auth` with `Depends(require(scope))` on every route. Scopes: `ingest:write`
  (ingest, jobs POST), `jobs:read` (GET /jobs/*), `inventory:write` (storeroom, match), `ai:use`
  (nameplate, copilot), `rules:read` (verdict).
- Keep backward compatibility: if `INGEST_API_KEY` is set, it is accepted as a service principal with all
  scopes for tenant `DEFAULT_TENANT_ID` (setting, default "default"), so existing clients keep working.
- Principal.tenant_id goes into `tenant_id_var` for logs and is what jobs use (remove the "default"
  fallback in routes/jobs.py when a principal exists).
- Settings: SUPABASE_JWT_SECRET, SUPABASE_JWKS_URL, SUPABASE_JWT_AUD, SUPABASE_JWT_ISS, DEFAULT_TENANT_ID.
- KeyStore stays in-memory/env-backed (`API_KEYS_JSON` env: list of {hash, tenant_id, scopes}); the store
  package will provide the persistent one later behind the same protocol.
- Decisions on open questions: `admin` scope bypasses scope checks for service principals only; dev mode only
  when APP_ENV=dev.
- Tests: each route rejects missing auth (401 AUTH_INVALID), wrong scope (403 FORBIDDEN), accepts JWT user and
  legacy key; tenant_id in access log; two tenants cannot read each other's jobs. Regenerate contracts +
  web types if the OpenAPI changes (security schemes).
