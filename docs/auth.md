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

User scopes come from `app_metadata.scopes` (list). For service keys the `admin` scope satisfies any scope; for users it does not, so a user needs each scope a route asks for.

A key that holds no scope but `ingest:write` and `jobs:read` (a collector's key) is also held to the routes the collector calls (`api/core/collector_keys.py`, brief 370); anywhere else it gets 403. A script that imports files through other routes needs a key with a further scope.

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
- 401 `AUTH_INVALID`: missing, malformed, expired, wrong aud/iss, bad signature, no tenant claim, unknown key. Response carries `WWW-Authenticate: Bearer`. "No tenant claim" means no claim and no membership that answers for it (below).
- 403 `FORBIDDEN`: authenticated, but lacks the scope.

## Security notes
- Signatures and key hashes compared with `hmac.compare_digest`.
- Tokens and keys never appear in logs or error bodies; rejections log only a short reason.
- Key stores persist hashes only (`hash_api_key`), never plaintext.
- A collector key (scopes `ingest:write` / `jobs:read` only) names the lines it serves; `PATCH /api-keys/{id}` changes them. It answers "not found" for other lines, and `POST /ingest/file` is closed to it. Keys without a list open every line.
- Dev mode is impossible once a JWT secret or JWKS URL is set, and outside `APP_ENV=dev`.

## KeyStore interface
```python
class KeyStore(Protocol):
    def lookup(self, api_key: str) -> ApiKeyRecord | None: ...
```
`InMemoryKeyStore` is for tests/dev; the store package supplies a persistent one.

## Tenants, members and the active tenant (brief 40)
Code: `services/api/src/api/routes/tenants.py`, `packages/store/src/store/tenants.py`.

**First sign-in.** A new user's JWT has no `app_metadata.tenant_id`. The tenant routes accept a
valid JWT without that claim (signature, `exp`, `aud`, `iss` still checked).
`POST /tenants {name}` creates a tenant and makes the caller its owner.

**A token with no tenant claim on every other route** (brief 325, `core/self_serve.py`). The company comes
from `tenant_member`: the only one the person belongs to, or the one named by `X-Tenant-ID` if they are a
member of it. Otherwise 401. An owner, admin or member holds the plant scopes (every route scope except `oem:*`,
never `admin`); a viewer holds the `:read` ones only. Routes with a permission-matrix check still apply it. Many write
routes have no such check (`scope_only` in `services/api/tests/inventory/`), so there the scope is the only guard.
A claim, when present, keeps working as before. Nothing is cached: a removal or a role change counts on the person's
next request, on every API instance (brief 330).

**Active tenant for a request.**
1. The JWT claim `app_metadata.tenant_id`, when present, wins.
2. Otherwise the `X-Tenant-ID` header, only if the caller is a member of that tenant (403 if not,
   including a malformed id). The header is never trusted on its own and never applies to API keys.
3. Neither: 400. `GET /tenants/active` returns `{tenant_id, role, source: jwt|header}`.

**Members.** Roles `owner`, `admin`, `member`. Only owner/admin invite or remove members; only an
owner removes an owner; any member may remove themselves; the last owner can never be removed
(409 `STORE_LAST_OWNER`). A user may belong to several tenants (`GET /tenants/me`).

**Invites.** `POST /tenants/{id}/invites {email, role: admin|member}` returns a token once
(`inv_...`); only its SHA-256 is stored (`tenant_invite.token_hash`). Invites expire after 7 days
and are single-use. `POST /invites/{token}/accept` joins the signed-in user; unknown, used and
expired tokens all return 404 (no oracle).

| Route | Who |
|---|---|
| `POST /tenants`, `GET /tenants/me`, `GET /tenants/active`, `POST /invites/{token}/accept` | any signed-in user |
| `GET /tenants/{id}/members` | members |
| `POST /tenants/{id}/invites`, `DELETE /tenants/{id}/members/{user_id}` | owner/admin (members may remove themselves) |

A company's API keys, webhooks, integrations and partner connections are read and changed by its owners and admins (`company.settings`, brief 392), or by someone holding the `admin` scope. API keys (service principals) get 403 on all tenant routes. Membership writes run in a service
session; `store.tenants` checks the caller's role before every change.
