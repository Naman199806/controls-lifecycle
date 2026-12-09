-- 0056 Try it sandbox and the files-only trial (brief 127). Additive only.
--
--  * sandbox_session: a short-lived tenant made from a template ("riverside-line2", fictional data written by us).
--    Created by the API with no login; the visitor holds a random token and only its SHA-256 is stored.
--    expires_at can never be more than 24 hours after created_at; the purge deletes the tenant (everything under
--    it cascades). A sandbox has no user: nobody signs in, the API reads it by token. Members of the tenant (none
--    for a sandbox) may read their own row; nothing else is granted.
--  * trial_workspace: marks a signed-up user's tenant as a files-only trial: no collector, no live connection,
--    no network access to the plant. The three flags are pinned by CHECK constraints so no code path can turn
--    them on while the row exists.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table sandbox_session (
  id          uuid primary key,
  tenant_id   uuid not null unique references tenant(id) on delete cascade,
  template    text not null check (template in ('riverside-line2')),
  token_hash  text not null unique check (char_length(token_hash) = 64),
  state       jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null,
  constraint sandbox_session_ttl check (expires_at > created_at and expires_at <= created_at + interval '24 hours')
);
create index sandbox_session_expires_idx on sandbox_session (expires_at);

alter table sandbox_session enable row level security;
create policy tenant_isolation on sandbox_session for select to authenticated
  using (tenant_id in (select my_tenant_ids()));

create table trial_workspace (
  tenant_id          uuid primary key references tenant(id) on delete cascade,
  files_only         boolean not null default true check (files_only),
  collector_enabled  boolean not null default false check (not collector_enabled),
  network_access     boolean not null default false check (not network_access),
  created_by         uuid references auth.users(id) on delete set null,
  created_at         timestamptz not null default now()
);

alter table trial_workspace enable row level security;
create policy tenant_isolation on trial_workspace for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
