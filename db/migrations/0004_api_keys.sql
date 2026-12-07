-- Persistent API keys (brief 30). Additive.
--  * Only the sha256 hash of a key is stored, never the key itself.
--  * prefix (first 8 chars) is shown in the UI to identify a key.
--  * Tenant members see and manage their tenant's keys through RLS.
--  * Authentication looks keys up by hash as service_role (bypasses RLS).

create table api_key (
  id            uuid primary key default gen_random_uuid(),
  tenant_id     uuid not null references tenant(id) on delete cascade,
  name          text not null check (length(name) between 1 and 200),
  prefix        text not null check (length(prefix) = 8),
  hash          text not null check (hash ~ '^[0-9a-f]{64}$'),
  scopes        text[] not null default '{}',
  created_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  last_used_at  timestamptz,
  revoked_at    timestamptz
);
create unique index api_key_hash_uidx on api_key (hash);
create index api_key_tenant_idx on api_key (tenant_id, id);

alter table api_key enable row level security;
create policy tenant_isolation on api_key for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
