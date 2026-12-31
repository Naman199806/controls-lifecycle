---
type: process
status: verified
verified: 2026-12-20 @ 4e71a511
description: A request proves who it is, gets one tenant, and every query runs inside that tenant's row-level security.
consumes: [../objects/plant-model/tenant.md, ../objects/plant-model/person-and-role.md]
produces: []
---

# Sign-in and tenancy

A request proves who it is, gets one tenant, and every query runs inside that tenant's row-level security.

## Input → Movement → Output

Input: a Bearer JWT or an `X-API-Key`. Movement: authenticate, resolve tenant, check the permission, open a tenant session. Output: only that tenant's rows.

## Why this shape

The tenant comes from `app_metadata.tenant_id` and never from `user_metadata`, which users can edit; a token without the claim (someone who signed themselves up) takes the company from `tenant_member` (`core/self_serve.py`). The database enforces the rest, so a route that forgets a filter still cannot leak.

## Steps

1. `Authenticator.authenticate` tries JWT, then API key (SHA-256 looked up), then dev mode (`core/auth.py:226`, `:263`); SSO-required tenants must use their IdP.
2. A route declares its permission with `require_permission` (`core/permissions.py:62`); 401 `AUTH_INVALID` means unknown caller, 403 `FORBIDDEN` means known and refused.
3. The route opens `tenant_session(engine, tenant_id, user_id)` (`store/session.py:47`), which sets the claims the policies read.
A collector's key (only `ingest:write` and `jobs:read`) is also held to the collector's own routes (`core/collector_keys.py`); a route the collector starts to use is added there. `tests/security/break_in` attacks every route on each PR.

4. Every tenant policy is `tenant_id in (select my_tenant_ids())` (`db/migrations/0001_core_schema.sql:24`, `:203`); `db/tests` fail a new table without it.

## In the browser

Nothing that needs a session is sent before it is known, and nothing that needs a company before there is one (brief 384). A new public request goes in `apps/web/lib/api/public-requests.ts`, else `z-public-pages.stack.ts` fails. The sign-in page, the invite and the first setup show who invited from the link alone (`features/line-members/invite-logic.ts`); those words are never trusted for access. A refused invite is always "not found": the page does not say why (brief 385; `z-first-pages.stack.ts`).

No part of a page asks for what the signed-in person would be refused (brief 386). `GET /access/me` names those reads (`refused`, from `api/access_reads.py`, using the routes' own rules), and a part that needs one is wrapped in `<MayRead read="/route">` (`features/access/may-read.tsx`), asked again at each page. The route check is unchanged and still decides. A new read that only some people get goes in `access_reads.py`, else `z-role-walk.stack.ts` (CI job `role-walk`) fails. Brief 392: a company's own API keys, webhooks, integrations and partner connections are its owners' and admins' (`require_company_admin` in `core/permissions.py`, reads and writes; Racklore staff pass by the `admin` scope; host secrets and `oem:*` keys stay staff only). The sales pipeline and `/admin/*` stay staff only. Menus, settings tabs and crumbs offer a page through `linkOpens` (`features/access/logic.ts`); `z-role-walk.stack.ts` opens every one of them per role.

## If you change this

- **Hits:** every route, SSO and SCIM, API keys, the collector key, tenant deletion, `docs/auth.md`.
- **Does not hit:** line roles beyond permission checks (those are API rules, not RLS); AI features (they never get a session).

## Points in from outside

- **Supabase** project URL, JWT secret or JWKS: rotating them logs everyone out.
- **API keys** held by collectors on plant PCs: revoking one stops that site's uploads.
- **A key's lines** (`api_key.line_ids`, brief 371): every collector route checks them (`api/key_lines.py`); a new collector route must too, or be left closed to tied keys (`core/collector_keys.py`). Plant PC sites are claimed by the key that checks in.

## Surfaces

| Surface | Role |
|---|---|
| API | authenticates |
| Supabase Auth | issues JWTs |
| Collector | uses an API key |
| Customer IdP | SSO and SCIM |

## See

- Objects: [tenant](../objects/plant-model/tenant.md), [person-and-role](../objects/plant-model/person-and-role.md)
- Source: [docs/auth.md](../../docs/auth.md), [docs/permissions.md](../../docs/permissions.md)
