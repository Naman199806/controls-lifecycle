-- Tenant invites (brief 40). Additive.
--  * Only the sha256 hash of an invite token is stored, never the token itself.
--  * Invites expire 7 days after creation (set by store.tenants.create_invite).
--  * Members of the tenant can read its invites through RLS; all writes go through
--    service_role (store.tenants), which checks the caller's role first.

create table tenant_invite (
  id           uuid primary key default gen_random_uuid(),
  tenant_id    uuid not null references tenant(id) on delete cascade,
  email        text not null check (length(email) between 3 and 320),
  role         text not null check (role in ('admin', 'member')),
  token_hash   text not null check (token_hash ~ '^[0-9a-f]{64}$'),
  invited_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  expires_at   timestamptz not null,
  accepted_at  timestamptz,
  accepted_by  uuid references auth.users(id) on delete set null
);
create unique index tenant_invite_token_hash_uidx on tenant_invite (token_hash);
create index tenant_invite_tenant_idx on tenant_invite (tenant_id, id);

alter table tenant_invite enable row level security;
create policy tenant_read on tenant_invite for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
