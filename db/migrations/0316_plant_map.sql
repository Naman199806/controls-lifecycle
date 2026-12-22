-- 0316 Plant map (brief 316): one floor plan per plant, from the plant's CAD drawing, and where each line sits on it.
-- Additive only.
--
--  * plant_plan: the plant's drawing bounds (mm, origin top-left, y down) and the background made from it on the server
--    (walls and whatever is not a line). One per plant; a new upload replaces it.
--  * plant_line_place: the outline of one line on that plan, as a person confirmed it. A line has at most one.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

create table plant_plan (
  plant_id        uuid primary key references plant(id) on delete cascade,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  width_mm        double precision not null check (width_mm > 0 and width_mm <= 10000000),
  depth_mm        double precision not null check (depth_mm > 0 and depth_mm <= 10000000),
  background_svg  text not null default '' check (char_length(background_svg) <= 4000000),
  source_name     text not null default '' check (char_length(source_name) <= 200),
  updated_by      uuid references auth.users(id) on delete set null,
  updated_at      timestamptz not null default now(),
  constraint plant_plan_tenant_plant unique (tenant_id, plant_id)
);
create index plant_plan_updated_by_idx on plant_plan (updated_by);

create table plant_line_place (
  line_id    uuid primary key references line(id) on delete cascade,
  plant_id   uuid not null,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  footprint  jsonb not null check (jsonb_typeof(footprint) = 'array'),
  foreign key (tenant_id, plant_id) references plant_plan (tenant_id, plant_id) on delete cascade
);
create index plant_line_place_plan_idx on plant_line_place (tenant_id, plant_id);

alter table plant_plan enable row level security;
alter table plant_line_place enable row level security;
create policy tenant_isolation on plant_plan for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on plant_line_place for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
