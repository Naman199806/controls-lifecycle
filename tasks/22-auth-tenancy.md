# 22 Auth and tenancy in the API

Goal: real users (Supabase Auth JWT) and machine clients (on-prem collector API keys), with tenant_id set
for every request so logs, jobs and RLS all carry it.

Own: `services/api/src/api/core/auth.py`, `services/api/tests/core/test_auth_core.py`, `docs/auth.md`.
Do NOT edit main.py, routes, or other core files (list required wiring under Integration notes).

- `authenticate(request) -> Principal{kind: "user"|"service", user_id|null, tenant_id, scopes}`:
  1) `Authorization: Bearer <jwt>`: verify Supabase JWT (HS256 secret SUPABASE_JWT_SECRET or JWKS URL),
     check exp/aud/iss, tenant_id from `app_metadata.tenant_id` claim. 2) `X-API-Key`: hashed key lookup via
     a `KeyStore` protocol (in-memory impl + interface for the store package), keys bound to one tenant and
     scopes (e.g. ingest:write). 3) dev mode (APP_ENV=dev, nothing configured): fixed dev principal.
- FastAPI dependency `require(scope)`; sets `tenant_id_var` contextvar (api.core.request_id) so logs include it.
- Constant-time comparisons, no token or key in logs, 401 `AUTH_INVALID` vs 403 `FORBIDDEN` distinction.
- Tests: valid/expired/wrong-aud JWT, missing tenant claim, API key scopes, dev mode, tenant in log line.
