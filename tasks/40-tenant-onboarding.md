# 40 Tenant onboarding and members

Own: `packages/store/src/store/tenants.py` (+ tests), `services/api/src/api/routes/tenants.py` + `schemas/tenants.py`
(+ tests), `db/migrations/0007_*.sql` only if needed (invites table). List wiring under Integration notes.

- First sign-in: `POST /tenants` {name} creates a tenant and makes the caller its owner (service session, then all
  further calls are tenant-scoped). A user may belong to several tenants; `GET /tenants/me` lists them with role.
- Members: `GET /tenants/{id}/members`, `POST /tenants/{id}/invites` {email, role} -> invite token (hashed at rest,
  7-day expiry), `POST /invites/{token}/accept` (signed-in user joins), `DELETE /tenants/{id}/members/{user_id}`.
  Roles owner/admin/member; only owner/admin manage members; the last owner cannot be removed.
- The active tenant for a request: JWT claim `app_metadata.tenant_id` when present, else header `X-Tenant-ID`
  validated against membership (403 if not a member). Document this in docs/auth.md.
- Replace the raw SQL tenant creation in scripts/seed_demo.py with store.tenants (that one edit is allowed).
- Tests: create + owner, invite accept, role checks, last-owner protection, cross-tenant header rejected.
