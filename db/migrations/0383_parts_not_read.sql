-- 0383 Parts made while we did not read (brief 383). Additive only: one new table.
--
--  * parts_not_read: what a connection's counter moved across a stretch that was not read: the machine, from when
--    reading stopped to the first reading after, and how many good or reject parts. Never spread over hours and never
--    part of production_run, so availability, performance, quality and OEE stay what they were.
--  * at_least: a reset inside the stretch hides the parts before it.
-- Read-only toward the plant: these are our own numbers, worked out again with the hours around them.

create table parts_not_read (
  id            uuid primary key,                                   -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  connection_id uuid not null references connection(id) on delete cascade,
  line_id       uuid not null references line(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  role          text not null check (role in ('good', 'reject')),
  from_ts       timestamptz not null,
  to_ts         timestamptz not null,
  parts         integer not null check (parts >= 0),
  at_least      boolean not null default false,
  constraint parts_not_read_order check (to_ts > from_ts),
  constraint parts_not_read_once unique (connection_id, machine_id, role, to_ts)
);
create index parts_not_read_line_idx on parts_not_read (line_id, to_ts);
create index parts_not_read_tenant_idx on parts_not_read (tenant_id);
create index parts_not_read_machine_idx on parts_not_read (machine_id);

alter table parts_not_read enable row level security;
create policy tenant_isolation on parts_not_read for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  -- FK checks bypass RLS: the connection and its line and machine must be the same company's
  with check (tenant_id in (select my_tenant_ids())
              and exists (select 1 from connection c where c.id = connection_id and c.tenant_id = parts_not_read.tenant_id)
              and exists (select 1 from line l where l.id = line_id and l.tenant_id = parts_not_read.tenant_id)
              and exists (select 1 from machine m where m.id = machine_id and m.tenant_id = parts_not_read.tenant_id));
