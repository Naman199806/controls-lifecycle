-- 0040 Pilot onboarding and tracker (brief 107). Additive only.
--
--  * pilot: one design-partner pilot on one line: start date, the goals agreed up front, the baseline
--    KPIs (downtime hours, MTTR, repeat faults over the 90 days before the start, as captured) and the
--    line's cost of downtime per hour with where that figure came from. One pilot per line.
--  * pilot_result: a result of the pilot ("found 14 parts", "avoided a 6-hour stop"), its value and unit,
--    the evidence ids it rests on (device:<id>, work_order:<id>, ...) and who confirmed it. A result
--    counts in the pilot report only once a person confirmed it (confirmed_by + confirmed_at).
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table pilot (
  id              uuid primary key,                          -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  line_id         uuid not null references line(id) on delete cascade,
  start_date      date not null,
  goals           jsonb not null default '[]'::jsonb,        -- ["Find parts with no spare", ...]
  baseline        jsonb not null default '{}'::jsonb,        -- {downtime_hours, mttr_hours, repeat_faults, ...}
  cost_per_hour   numeric(12, 2) not null check (cost_per_hour >= 0),
  cost_source     text not null check (char_length(cost_source) between 1 and 500),
  status          text not null default 'active' check (status in ('active', 'closed')),
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint pilot_tenant_id_uniq unique (tenant_id, id),          -- target of tenant-scoped FKs
  constraint pilot_one_per_line unique (tenant_id, line_id),
  constraint pilot_goals_array check (jsonb_typeof(goals) = 'array' and jsonb_array_length(goals) <= 10),
  constraint pilot_baseline_object check (jsonb_typeof(baseline) = 'object')
);
create index pilot_line_idx on pilot (line_id);
create index pilot_created_by_idx on pilot (created_by);

alter table pilot enable row level security;
create policy tenant_isolation on pilot for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table pilot_result (
  id              uuid primary key,                          -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  pilot_id        uuid not null,
  kind            text not null check (kind in ('parts_found', 'stop_avoided', 'downtime_reduced',
                                                'repeat_fault_fixed', 'knowledge_added', 'other')),
  value           numeric(14, 2) not null check (value >= 0),
  unit            text not null check (unit in ('parts', 'hours', 'faults', 'machines', 'usd', 'count')),
  summary         text not null check (char_length(summary) between 1 and 300),
  evidence_ids    text[] not null default '{}' check (cardinality(evidence_ids) <= 200),
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  confirmed_by    uuid references auth.users(id) on delete set null,
  confirmed_at    timestamptz,
  constraint pilot_result_confirmed_at check (confirmed_by is null or confirmed_at is not null),
  -- FK checks bypass RLS: pairing tenant_id with the pilot stops a result pointing at another tenant's pilot
  constraint pilot_result_pilot_fk foreign key (tenant_id, pilot_id)
    references pilot (tenant_id, id) on delete cascade
);
create index pilot_result_pilot_idx on pilot_result (tenant_id, pilot_id, id);
create index pilot_result_created_by_idx on pilot_result (created_by);
create index pilot_result_confirmed_by_idx on pilot_result (confirmed_by);

alter table pilot_result enable row level security;
create policy tenant_isolation on pilot_result for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
