-- 0057 Line members: who may read a line's main, with a role and, for contractors, an end date (brief 128).
-- Additive: one new setting (default on, so nothing changes until a plant turns it off) and a narrower read
-- policy on line main (library_item / library_revision). Writes keep the tenant check they already had.
--
--  * line_member: one row per (line, person) with a role (owner | engineer | maintenance | operator | viewer |
--    contractor). A contractor must have an end date `until`; from the day after it the row grants nothing.
--  * tenant_line_access.everyone_reads_every_line (default on): while on, every member of the plant reads every
--    line's main. Turn it off and only owners/admins and people with a live line_member row read a line.
--  * A line_member row always wins over the setting for that person: an expired row (a contractor past `until`)
--    denies even while the setting is on, because the plant scoped that person to the line on purpose.
--  * Owners and admins of the company always read every line (they manage access).
--  * Only company owners/admins and the line's own `owner` members add, change or remove line members.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table line_member (
  id            uuid primary key default gen_random_uuid(),
  tenant_id     uuid not null references tenant(id) on delete cascade,
  line_id       uuid not null references line(id) on delete cascade,
  user_id       uuid not null references auth.users(id) on delete cascade,
  role          text not null check (role in ('owner', 'engineer', 'maintenance', 'operator', 'viewer', 'contractor')),
  display_name  text not null check (char_length(display_name) between 1 and 120),
  until         date,
  added_by      uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint line_member_one_per_line unique (line_id, user_id),
  constraint line_member_contractor_ends check (role <> 'contractor' or until is not null)
);
create index line_member_tenant_line_idx on line_member (tenant_id, line_id);
create index line_member_user_idx on line_member (user_id);
create index line_member_added_by_idx on line_member (added_by);
create index line_member_until_idx on line_member (until) where until is not null;

create table tenant_line_access (
  tenant_id                  uuid primary key references tenant(id) on delete cascade,
  everyone_reads_every_line  boolean not null default true,
  updated_by                 uuid references auth.users(id) on delete set null,
  updated_at                 timestamptz not null default now()
);
create index tenant_line_access_updated_by_idx on tenant_line_access (updated_by);

-- Access functions. SECURITY DEFINER so they read line_member / tenant_member without recursing into RLS.
create or replace function line_can_read(p_tenant uuid, p_line uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select case
    when p_tenant not in (select tenant_id from tenant_member where user_id = auth.uid()) then false
    when exists (select 1 from tenant_member where tenant_id = p_tenant and user_id = auth.uid()
                   and role in ('owner', 'admin')) then true
    when exists (select 1 from line_member where line_id = p_line and user_id = auth.uid())
      then exists (select 1 from line_member where line_id = p_line and user_id = auth.uid()
                     and (until is null or until >= current_date))
    else coalesce((select everyone_reads_every_line from tenant_line_access where tenant_id = p_tenant), true)
  end
$$;

create or replace function line_can_manage(p_tenant uuid, p_line uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from tenant_member where tenant_id = p_tenant and user_id = auth.uid()
                   and role in ('owner', 'admin'))
      or exists (select 1 from line_member where line_id = p_line and tenant_id = p_tenant and user_id = auth.uid()
                   and role = 'owner' and (until is null or until >= current_date))
$$;

revoke execute on function line_can_read(uuid, uuid) from public;
revoke execute on function line_can_manage(uuid, uuid) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke execute on function line_can_read(uuid, uuid) from anon';
    execute 'revoke execute on function line_can_manage(uuid, uuid) from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant execute on function line_can_read(uuid, uuid) to authenticated';
    execute 'grant execute on function line_can_manage(uuid, uuid) to authenticated';
  end if;
end $$;

alter table line_member enable row level security;
create policy member_read on line_member for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy manager_insert on line_member for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and line_can_manage(tenant_id, line_id));
create policy manager_update on line_member for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and line_can_manage(tenant_id, line_id))
  with check (tenant_id in (select my_tenant_ids()) and line_can_manage(tenant_id, line_id));
create policy manager_delete on line_member for delete to authenticated
  using (tenant_id in (select my_tenant_ids()) and line_can_manage(tenant_id, line_id));

alter table tenant_line_access enable row level security;
create policy access_read on tenant_line_access for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_insert on tenant_line_access for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids()));
create policy admin_update on tenant_line_access for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));

-- Line main reads go through the line rule. Same tenant check as before plus line_can_read, for every command,
-- so someone who may not read a line can not change its items blind either.
drop policy tenant_isolation on library_item;
create policy line_access on library_item for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and line_can_read(tenant_id, line_id))
  with check (tenant_id in (select my_tenant_ids()) and line_can_read(tenant_id, line_id));

drop policy tenant_isolation on library_revision;
create policy line_access on library_revision for all to authenticated
  using (tenant_id in (select my_tenant_ids())
         and exists (select 1 from library_item i where i.id = library_revision.item_id))
  with check (tenant_id in (select my_tenant_ids())
              and exists (select 1 from library_item i where i.id = library_revision.item_id));
