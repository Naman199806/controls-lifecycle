# 44 Web: review queue and team screens

Own: `apps/web/**` except generated `lib/api/schema.d.ts`.

- `/review`: pending AI proposals (lifecycle) from `GET /review/pending` with source link, supporting quote highlighted,
  confidence, verification status; detail drawer; Confirm / Reject (with reason) via POST; optimistic update with rollback
  on error; empty state explaining what the queue is. Rejected/unverified items cannot be confirmed (disable + tooltip).
- `/settings/team`: members list with roles (`GET /tenants/{id}/members`), invite by email + role (`POST /tenants/{id}/invites`,
  show the invite link once with copy button), remove member (blocked for the last owner with a clear message).
- `/settings/api-keys`: list keys (prefix, scopes, last used), create (show the key ONCE with copy + warning), revoke.
- `/onboarding`: first sign-in with no tenant -> create company (`POST /tenants`) then land on /plants.
- Tenant switcher in the header when a user belongs to several tenants (sends `X-Tenant-ID`).
- Mock data for all screens. lint/build/check:api pass.
