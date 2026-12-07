# Auth and tenancy (API)

Code: `services/api/src/api/core/auth.py`. Tests: `services/api/tests/core/test_auth_core.py`.

## Principal
`authenticate(request) -> Principal(kind, user_id, tenant_id, scopes)`; `kind` is `user` or `service`.

## Credential paths (first match wins)
| Header | Who | Verification | Tenant from |
|---|---|---|---|
| `Authorization: Bearer <jwt>` | Supabase user | HS256 with `SUPABASE_JWT_SECRET`, or JWKS (`SUPABASE_JWKS_URL`, RS256/ES256, needs `PyJWT[crypto]`). `exp`, `aud`, `iss` checked; `alg` must match (no `none`) | `app_metadata.tenant_id` (never `user_metadata`, which users can edit) |
| `X-API-Key: <key>` | On-prem collector | SHA-256 hash looked up through a `KeyStore` | the key's record (one tenant, fixed scopes, e.g. `ingest:write`) |
| none | Dev only | `APP_ENV=dev` and no JWT secret/JWKS configured | fixed `dev-tenant`, scopes `read`, `ingest:write`, `admin` |

User scopes come from `app_metadata.scopes` (list). The `admin` scope satisfies any scope.

## Config (env)
`APP_ENV`, `SUPABASE_JWT_SECRET`, `SUPABASE_JWKS_URL`, `SUPABASE_JWT_AUD` (default `authenticated`), `SUPABASE_JWT_ISS` (optional, checked when set).

## Using it
```python
authn = Authenticator(AuthConfig.from_env(), key_store)
@router.post("/ingest")
def ingest(p: Principal = Depends(authn.require("ingest:write"))): ...
```
`require(scope)` authenticates, checks the scope, sets `tenant_id_var` for the request (log lines, jobs and RLS carry it) and resets it afterwards.

## Errors
- 401 `AUTH_INVALID`: missing, malformed, expired, wrong aud/iss, bad signature, no tenant claim, unknown key. Response carries `WWW-Authenticate: Bearer`.
- 403 `FORBIDDEN`: authenticated, but lacks the scope.

## Security notes
- Signatures and key hashes compared with `hmac.compare_digest`.
- Tokens and keys never appear in logs or error bodies; rejections log only a short reason.
- Key stores persist hashes only (`hash_api_key`), never plaintext.
- Dev mode is impossible once a JWT secret or JWKS URL is set, and outside `APP_ENV=dev`.

## KeyStore interface
```python
class KeyStore(Protocol):
    def lookup(self, api_key: str) -> ApiKeyRecord | None: ...
```
`InMemoryKeyStore` is for tests/dev; the store package supplies a persistent one.
