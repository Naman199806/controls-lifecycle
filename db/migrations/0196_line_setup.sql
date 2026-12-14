-- 0196 Add a line, step by step (brief 196). Additive only.
--
--  * line_setup: one row per line being set up. basics (products, shift pattern, ideal rate, planned stops) and
--    people (owner, maintenance lead) are small JSON documents the wizard saves as it goes; step is the furthest
--    step reached (leave and resume); finished_at is set by "Finish"; sample marks a line made from the sample
--    packaging line, so it is labelled sample everywhere.
--  * line_station: stations in flow order. Reordering or renaming updates the row, so the station keeps its id and
--    everything attached to it. At most one bottleneck (the constraint) per line.
--  * station_machine: which station a machine sits in, in order within the station, plus the setup details the
--    machine table has no column for (catalog number, serial, install year, criticality class A/B/C). The machine
--    itself stays in `machine`, so history, stops and work orders stay attached to it.
-- Tenant RLS like every tenant table. Read-only toward plant systems: nothing here is written to a PLC, MES or CMMS.

create table line_setup (
  line_id      uuid primary key references line(id) on delete cascade,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  basics       jsonb not null default '{}'::jsonb,
  people       jsonb not null default '{}'::jsonb,
  step         smallint not null default 1 check (step between 1 and 5),
  sample       boolean not null default false,
  finished_at  timestamptz,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create index line_setup_tenant_idx on line_setup (tenant_id);

create table line_station (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references tenant(id) on delete cascade,
  line_id        uuid not null references line(id) on delete cascade,
  name           text not null check (char_length(name) between 1 and 120),
  position       integer not null check (position >= 0),
  is_bottleneck  boolean not null default false,
  buffer_after   integer check (buffer_after is null or buffer_after between 0 and 100000),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create index line_station_line_idx on line_station (tenant_id, line_id, position);
create unique index line_station_one_bottleneck on line_station (line_id) where is_bottleneck;

create table station_machine (
  machine_id        uuid primary key references machine(id) on delete cascade,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  station_id        uuid not null references line_station(id) on delete cascade,
  position          integer not null default 0 check (position >= 0),
  catalog_number    text check (char_length(catalog_number) <= 120),
  serial            text check (char_length(serial) <= 120),
  install_year      smallint check (install_year between 1900 and 2100),
  criticality_class text check (criticality_class in ('A', 'B', 'C')),
  updated_at        timestamptz not null default now()
);
create index station_machine_station_idx on station_machine (tenant_id, station_id, position);

alter table line_setup enable row level security;
alter table line_station enable row level security;
alter table station_machine enable row level security;
create policy tenant_isolation on line_setup for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on line_station for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on station_machine for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
