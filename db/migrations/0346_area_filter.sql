-- 0346 Areas everywhere (brief 346). Additive only. Read-only toward plant systems.
--
--  * line_my_area: the area a person picked as "my area" on a line. Only the default of their own filter.
--  * alert_rule.area_id: a person's alert rule limited to one approved area. NULL (every rule that exists) = whole line.

create table line_my_area (
  line_id     uuid not null references line(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  area_id     text not null check (length(area_id) between 1 and 64),
  updated_at  timestamptz not null default now(),
  primary key (line_id, user_id)
);
create index line_my_area_user_idx on line_my_area (user_id);
create index line_my_area_tenant_idx on line_my_area (tenant_id);

alter table line_my_area enable row level security;
create policy line_my_area_own on line_my_area for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

alter table alert_rule add column area_id text check (area_id is null or length(area_id) between 1 and 64);
