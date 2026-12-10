-- 0064 Pilot focus (brief 141): one line, one problem, five things on screen. Additive only.
--
--  * tenant_focus: an admin's explicit choice to show the short "pilot focus" sidebar (Home, Stops, Line main,
--    Results, Review, everything else under More) or the full one. No row = the default, which the app computes:
--    on while the tenant has a pilot (a proposed or active pilot plan, brief 115/116, or an active pilot, brief 107),
--    off otherwise. Removing the row returns the tenant to that default.
--  * Every member reads it (the sidebar needs it); only owners and admins (my_admin_tenant_ids, 0037) write it.
--    It changes what the menu shows, never what a person may open: hidden pages keep working by URL.
--
-- Read-only toward the plant: nothing here touches a PLC, MES or CMMS.

create table tenant_focus (
  tenant_id   uuid primary key references tenant(id) on delete cascade,
  enabled     boolean not null,
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now()
);
create index tenant_focus_updated_by_idx on tenant_focus (updated_by);

alter table tenant_focus enable row level security;
create policy tenant_read on tenant_focus for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_insert on tenant_focus for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids()));
create policy admin_update on tenant_focus for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));
create policy admin_delete on tenant_focus for delete to authenticated
  using (tenant_id in (select my_admin_tenant_ids()));
