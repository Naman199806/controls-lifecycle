-- 0321 Company "AI off" switch (brief 321). Additive only.
--
--  * tenant_ai_setting: one row per company that ever changed it. No row, or ai_off = false, means AI is on.
--    Every member reads it (screens say when AI is off); only owners/admins (my_admin_tenant_ids()) write it.
--    Each change is written to the audit log by the API in the same transaction.
-- Read-only toward plant systems.

create table tenant_ai_setting (
  tenant_id   uuid primary key references tenant(id) on delete cascade,
  ai_off      boolean not null default false,
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now()
);
create index tenant_ai_setting_updated_by_idx on tenant_ai_setting (updated_by);

alter table tenant_ai_setting enable row level security;
create policy member_read on tenant_ai_setting for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_insert on tenant_ai_setting for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids()));
create policy admin_update on tenant_ai_setting for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));
