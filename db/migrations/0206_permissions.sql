-- 0206 Who can do what (brief 206). Additive only.
--
--  * permission_override: an admin TIGHTENS the fixed defaults (store.permissions.ACTIONS). One deny row removes a role
--    from an action for the whole plant (team_id null) or for the members of one team. There is no "allow" row: a plant
--    can never loosen a default, and the safety floor is checked in the store before a row is written.
--  * plant_security: per plant session timeout (minutes). Enforced by the web session; the API serves it.
--  * access_link gains last_opened_at and open_count so Settings > Links can say when a board or guest link was last used.
-- Tenant RLS like every tenant table; changing overrides or timeouts needs an owner or admin (also checked in the store).

create table permission_override (
  id          bigint generated always as identity primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  action      text not null check (char_length(action) between 1 and 80),
  role        text not null check (role in ('manager', 'maintenance', 'line_owner', 'quality', 'controls')),
  team_id     uuid references team(id) on delete cascade,
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now()
);
create unique index permission_override_uidx on permission_override (tenant_id, action, role, coalesce(team_id, '00000000-0000-0000-0000-000000000000'));
create index permission_override_team_idx on permission_override (team_id) where team_id is not null;
create index permission_override_created_by_idx on permission_override (created_by);

create table plant_security (
  plant_id                 uuid primary key references plant(id) on delete cascade,
  tenant_id                uuid not null references tenant(id) on delete cascade,
  session_timeout_minutes  integer not null default 480 check (session_timeout_minutes between 15 and 1440),
  updated_by               uuid references auth.users(id) on delete set null,
  updated_at               timestamptz not null default now()
);
create index plant_security_tenant_idx on plant_security (tenant_id);
create index plant_security_updated_by_idx on plant_security (updated_by);

alter table permission_override enable row level security;
alter table plant_security enable row level security;

create policy tenant_read on permission_override for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on permission_override for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));
create policy tenant_read on plant_security for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on plant_security for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));

alter table access_link
  add column if not exists last_opened_at timestamptz,
  add column if not exists open_count integer not null default 0 check (open_count >= 0);
