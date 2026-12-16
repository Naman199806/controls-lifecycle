-- 0224 The KPI library (brief 224). Additive only.
--
--  * kpi_value: one computed value per KPI, owner, day or week. Written by the worker (or an admin's "recompute");
--    value is null exactly when status is 'no_data'. parts: the inputs, so a value can be explained and rolled up.
--    Department owners carry department_key and plant_id (null = company).
--  * kpi_custom: an admin's own KPI built from existing measures, with a written definition.
-- Read-only toward plant systems.

create table kpi_value (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  kpi_key        text not null check (char_length(kpi_key) between 1 and 80),
  owner_kind     text not null check (owner_kind in ('line', 'machine', 'team', 'person', 'department')),
  owner_id       uuid not null,
  plant_id       uuid references plant(id) on delete cascade,
  department_key text,
  grain          text not null check (grain in ('day', 'week')),
  period_start   date not null,
  value          double precision,
  status         text not null check (status in ('live', 'partial', 'no_data')),
  coverage_pct   double precision not null check (coverage_pct between 0 and 100),
  feed_hint      text not null default '',
  parts          jsonb not null default '{}'::jsonb,
  computed_at    timestamptz not null default now(),
  primary key (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start),
  constraint kpi_value_no_data_has_no_number check ((value is null) = (status = 'no_data'))
);
create index kpi_value_owner_idx on kpi_value (tenant_id, owner_kind, owner_id, grain, period_start);
create index kpi_value_plant_idx on kpi_value (plant_id) where plant_id is not null;
alter table kpi_value enable row level security;
create policy tenant_isolation on kpi_value for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table kpi_custom (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  key            text not null check (key ~ '^custom_[0-9a-f]{10}$'),
  name           text not null check (char_length(name) between 1 and 80),
  definition     text not null check (char_length(definition) between 10 and 1000),
  department_key text not null,
  unit           text not null default '' check (char_length(unit) <= 20),
  direction      text not null check (direction in ('up', 'down')),
  owner_kind     text not null check (owner_kind in ('line', 'machine', 'department')),
  op             text not null check (op in ('sum', 'ratio', 'average', 'per_unit')),
  measures       text[] not null check (cardinality(measures) between 1 and 6),
  created_by     uuid references auth.users(id) on delete set null,
  created_at     timestamptz not null default now(),
  primary key (tenant_id, key)
);
create index kpi_custom_created_by_idx on kpi_custom (created_by);
alter table kpi_custom enable row level security;
create policy tenant_read on kpi_custom for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on kpi_custom for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));
