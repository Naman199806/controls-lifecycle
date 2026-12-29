-- 0374 Test on one machine (brief 374). Additive only.
--
--  * machine_test: one guided run against a real (or simulated) machine: who, which machine, when it ends, the limits
--    fixed when it started and what the connection looked like then. It lives here, so it goes on after a closed
--    laptop or a restart. Set afterwards: stopped_at, and once, an hour after the end, the result as it was then, so
--    that a later clock correction, a changed map or raw values cleaned up by retention cannot rewrite an old test.
--  * machine_test_tap: what the person at the machine tapped. Append only (an "undo" is one more row), kept apart from
--    the measured data, which it never changes.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS. Tenant tables with RLS.

create table machine_test (
  id            uuid primary key,                                 -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  connection_id uuid not null,
  machine_id    uuid not null references machine(id) on delete cascade,
  person_name   text not null check (char_length(person_name) between 1 and 120),
  started_by    uuid references auth.users(id) on delete set null,
  started_at    timestamptz not null,
  ends_at       timestamptz not null,
  stopped_at    timestamptz,
  limits        jsonb not null,
  source        text not null check (source in ('simulator', 'real', 'unknown')),
  result        jsonb,
  kept_at       timestamptz,
  constraint machine_test_result_once check ((result is null) = (kept_at is null)),
  constraint machine_test_tenant_id_uniq unique (tenant_id, id),
  constraint machine_test_limits_object check (jsonb_typeof(limits) = 'object'),
  constraint machine_test_times check (ends_at > started_at),
  -- FK checks bypass RLS: pairing tenant_id with the connection stops a run on another tenant's connection
  constraint machine_test_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
create index machine_test_connection_idx on machine_test (tenant_id, connection_id, id);
create index machine_test_machine_idx on machine_test (machine_id);
create index machine_test_started_by_idx on machine_test (started_by);

alter table machine_test enable row level security;
create policy tenant_isolation on machine_test for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table machine_test_tap (
  id          uuid primary key,                                   -- made by the phone: a retry is the same tap
  tenant_id   uuid not null references tenant(id) on delete cascade,
  test_id     uuid not null,
  kind        text not null check (kind in ('stopped', 'running', 'counter_start', 'counter_end', 'cable_out',
                                            'cable_in', 'cable_skip', 'undo')),
  at          timestamptz not null,
  value       bigint check (value >= 0),
  created_by  uuid references auth.users(id) on delete set null,
  constraint machine_test_tap_test_fk foreign key (tenant_id, test_id)
    references machine_test (tenant_id, id) on delete cascade,
  constraint machine_test_tap_counter check ((kind in ('counter_start', 'counter_end')) = (value is not null))
);
create index machine_test_tap_test_idx on machine_test_tap (tenant_id, test_id, at, id);
create index machine_test_tap_created_by_idx on machine_test_tap (created_by);

alter table machine_test_tap enable row level security;
create policy tenant_isolation on machine_test_tap for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
