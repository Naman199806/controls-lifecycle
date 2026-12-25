-- 0340 Line areas (brief 340): the named areas a line is split into, in flow order, as the line owner approved them.
-- One row per line: areas = [{"id", "name", "machine_ids": [...]}]. A suggestion by rule is never stored; only what a
-- person approved, with who and when. Additive only. Read-only toward plant systems.

create table line_area (
  line_id      uuid primary key references line(id) on delete cascade,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  areas        jsonb not null check (jsonb_typeof(areas) = 'array'),
  approved_by  uuid references auth.users(id) on delete set null,
  approved_at  timestamptz not null default now()
);
create index line_area_tenant_idx on line_area (tenant_id);
create index line_area_approved_by_idx on line_area (approved_by);

alter table line_area enable row level security;
create policy tenant_isolation on line_area for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
