-- 0217 Maintenance by usage (brief 217). Additive only.
--
--  * usage_settings: the plant's warning percent for usage PM (default 90).
--  * usage_meter: one meter per machine and kind (run_hours | cycles | parts). Whether it is read from a mapped signal
--    or typed by hand is decided by the line's signal map, not stored. check_reason: why brief 214 says "check this".
--  * usage_reading: usage per meter per UTC day, from the signal (recomputed by the worker) or from a hand reading
--    (with who and when; `reading` is the number on the meter, on the day it was read).
--  * usage_plan: PM due every N run hours / cycles / parts / days, whichever comes first. Used since the last service =
--    sum of usage from base_on, minus the base_* offset (what was already used on that day). ticket_id is the one open
--    PM ticket, so there can never be two.
--  * usage_service: each time a PM ticket closed: what the plan had used and what the meters read.
-- Read-only toward plant systems. Tenant tables with the usual RLS policy.

create table usage_settings (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  warn_pct    integer not null default 90 check (warn_pct between 1 and 100),
  primary key (tenant_id, plant_id)
);
alter table usage_settings enable row level security;
create policy tenant_isolation on usage_settings for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table usage_meter (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  kind          text not null check (kind in ('run_hours', 'cycles', 'parts')),
  per_cycle     integer not null default 1 check (per_cycle between 1 and 100000),   -- parts made by one cycle
  computed_to   date,
  check_reason  text check (check_reason is null or char_length(check_reason) <= 500),
  unique (tenant_id, id),
  unique (tenant_id, machine_id, kind)
);
alter table usage_meter enable row level security;
create policy tenant_isolation on usage_meter for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table usage_reading (
  tenant_id    uuid not null references tenant(id) on delete cascade,
  meter_id     uuid not null,
  day          date not null,
  source       text not null check (source in ('signal', 'manual')),
  usage        double precision not null check (usage >= 0),
  reading      double precision check (reading >= 0),
  by_user      uuid references auth.users(id) on delete set null,
  by_name      text check (by_name is null or char_length(by_name) <= 120),
  recorded_at  timestamptz not null default now(),
  primary key (meter_id, day, source),
  constraint usage_reading_meter_fk foreign key (tenant_id, meter_id)
    references usage_meter (tenant_id, id) on delete cascade
);
create index usage_reading_tenant_idx on usage_reading (tenant_id);
alter table usage_reading enable row level security;
create policy tenant_isolation on usage_reading for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table usage_plan (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  title            text not null check (char_length(title) between 1 and 160),
  every_run_hours  integer check (every_run_hours between 1 and 1000000),
  every_cycles     integer check (every_cycles between 1 and 1000000000),
  every_parts      integer check (every_parts between 1 and 1000000000),
  every_days       integer check (every_days between 1 and 3650),
  base_on          date not null,
  base_run_hours   double precision not null default 0,
  base_cycles      double precision not null default 0,
  base_parts       double precision not null default 0,
  status           text not null default 'active' check (status in ('active', 'retired')),
  ticket_id        uuid references ticket(id) on delete set null,
  created_by       uuid references auth.users(id) on delete set null,
  created_by_name  text not null check (char_length(created_by_name) between 1 and 120),
  created_at       timestamptz not null default now(),
  unique (tenant_id, id),
  constraint usage_plan_has_an_interval
    check (num_nonnulls(every_run_hours, every_cycles, every_parts, every_days) >= 1)
);
create index usage_plan_machine_idx on usage_plan (tenant_id, machine_id) where status = 'active';
create index usage_plan_ticket_idx on usage_plan (ticket_id) where ticket_id is not null;
alter table usage_plan enable row level security;
create policy tenant_isolation on usage_plan for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table usage_service (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  plan_id      uuid not null,
  ticket_id    uuid not null,
  done_on      date not null,
  outcome      text not null,
  used         jsonb not null default '{}'::jsonb,       -- used since the previous service, per kind and days
  meters       jsonb not null default '{}'::jsonb,       -- the meter totals at close
  by_name      text not null,
  at           timestamptz not null default now(),
  unique (plan_id, ticket_id),
  constraint usage_service_plan_fk foreign key (tenant_id, plan_id)
    references usage_plan (tenant_id, id) on delete cascade
);
create index usage_service_tenant_idx on usage_service (tenant_id);
alter table usage_service enable row level security;
create policy tenant_isolation on usage_service for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
