-- 0368 Silence has a proof (brief 368). Additive only.
--
--  * connection_reading: the stretches in which the collector was really reading a connection, as the collector itself
--    recorded them on the plant PC. Inside a stretch, no values means nothing changed; between two stretches nothing
--    was read, and that is written to connection_gap like any other stretch that could not be read.
-- Read-only toward plant systems: nothing here is written to a PLC, SCADA, historian or MES. Tenant table, usual RLS.

create table connection_reading (
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  stretch_id       uuid not null,                                        -- made by the collector: a resend is the same
  started_at       timestamptz not null,
  until_at         timestamptz not null,                                 -- the last moment known good
  ended            text check (ended in ('stopped', 'source_down', 'power_off')),     -- null: still being read
  reported_at      timestamptz not null default now(),
  primary key (connection_id, stretch_id),
  constraint connection_reading_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade,
  constraint connection_reading_order check (until_at >= started_at)
);
create index connection_reading_conn_idx on connection_reading (connection_id, until_at desc);
create index connection_reading_tenant_idx on connection_reading (tenant_id);

alter table connection_reading enable row level security;
create policy tenant_isolation on connection_reading for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
