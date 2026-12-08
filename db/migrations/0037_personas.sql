-- 0037 Personas and line ownership (brief 104). Additive only.
--
--  * member_profile: per tenant member, the persona that shapes their landing page, sidebar and density
--    (engineer = line owner, manager, maintenance) and their home line. A missing row means "the default for
--    my tenant role" (owner/admin -> manager, member/viewer -> engineer); the app computes that, not the DB.
--    Personas are UI shaping, NOT a security boundary: permissions stay the API scopes and tenant roles.
--  * line_owner: who owns which line (role owner) and who works on it (role member). Engineers open on the
--    line they own; maintenance sees work for their lines. An engineer may own several lines and picks them
--    themselves (first login, Settings > My lines): those rows are `confirmed = false` until an owner/admin
--    confirms or overrides them; rows an admin writes are confirmed.
--
-- Who may write: a member edits their own profile and claims or drops their own lines; tenant
-- owners/admins edit anyone's profile and every line assignment. Enforced twice: by RLS (below) and by
-- store.personas (clear 403 before SQL).
-- Read-only toward the plant: nothing here touches a PLC, MES or CMMS.

-- Tenants where the signed-in user is owner or admin. SECURITY DEFINER like my_tenant_ids(): it reads
-- tenant_member, whose own policy would otherwise recurse. Only signed-in users may call it.
create or replace function my_admin_tenant_ids() returns setof uuid
language sql stable security definer set search_path = public as $$
  select tenant_id from tenant_member where user_id = auth.uid() and role in ('owner', 'admin')
$$;
revoke execute on function my_admin_tenant_ids() from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke execute on function my_admin_tenant_ids() from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant execute on function my_admin_tenant_ids() to authenticated';
  end if;
end $$;

create table member_profile (
  tenant_id     uuid not null,
  user_id       uuid not null,
  persona       text not null check (persona in ('engineer', 'manager', 'maintenance')),
  home_line_id  uuid references line(id) on delete set null,
  updated_by    uuid references auth.users(id) on delete set null,
  updated_at    timestamptz not null default now(),
  primary key (tenant_id, user_id),
  -- Only members have a profile; leaving the tenant removes it.
  constraint member_profile_member_fk foreign key (tenant_id, user_id)
    references tenant_member (tenant_id, user_id) on delete cascade
);
create index member_profile_home_line_idx on member_profile (home_line_id);
create index member_profile_user_idx on member_profile (user_id);
create index member_profile_updated_by_idx on member_profile (updated_by);

alter table member_profile enable row level security;
create policy member_profile_read on member_profile for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy member_profile_write on member_profile for all to authenticated
  using (tenant_id in (select my_tenant_ids())
         and (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids())))
  with check (tenant_id in (select my_tenant_ids())
              and (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids())));

create table line_owner (
  tenant_id   uuid not null,
  line_id     uuid not null references line(id) on delete cascade,
  user_id     uuid not null,
  role        text not null default 'owner' check (role in ('owner', 'member')),
  confirmed   boolean not null default false,                 -- true once an owner/admin set or confirmed it
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  primary key (tenant_id, line_id, user_id),
  constraint line_owner_member_fk foreign key (tenant_id, user_id)
    references tenant_member (tenant_id, user_id) on delete cascade
);
create index line_owner_line_idx on line_owner (line_id);
create index line_owner_user_idx on line_owner (tenant_id, user_id);
create index line_owner_created_by_idx on line_owner (created_by);

alter table line_owner enable row level security;
create policy line_owner_read on line_owner for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
-- Admins write anything; a member writes only their own rows, and never marks them confirmed.
create policy line_owner_write on line_owner for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids())
              or (tenant_id in (select my_tenant_ids()) and user_id = auth.uid() and not confirmed));
create policy line_owner_update on line_owner for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids())
         or (tenant_id in (select my_tenant_ids()) and user_id = auth.uid()))
  with check (tenant_id in (select my_admin_tenant_ids())
              or (tenant_id in (select my_tenant_ids()) and user_id = auth.uid() and not confirmed));
create policy line_owner_delete on line_owner for delete to authenticated
  using (tenant_id in (select my_admin_tenant_ids())
         or (tenant_id in (select my_tenant_ids()) and user_id = auth.uid()));
