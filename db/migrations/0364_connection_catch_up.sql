-- 0364 Monday morning catch-up (brief 363). Additive only.
--
--  * connection_catch_up: one row per time a connection came back and sent what it had kept while the server could not
--    be reached. It says how far the numbers have got (`upto`), what is still to be worked out (`pending_from`,
--    `pending_to`), what the time left is measured from, and which stretch was an outage: a stop that ended inside it
--    is recorded with its real times and pages nobody.
-- Read-only toward plant systems: nothing here is written to a PLC, SCADA, historian or MES. Tenant table, usual RLS.

create table connection_catch_up (
  id               uuid primary key,                                     -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  from_ts          timestamptz not null,                                 -- the oldest value that was waiting
  reconnected_at   timestamptz not null,                                 -- when the server heard from it again
  upto             timestamptz,                                          -- the numbers include the values up to here
  pending_from     timestamptz,                                          -- stored, not yet worked into the numbers
  pending_to       timestamptz,
  first_pos        timestamptz,                                          -- the rate: first backlog batch ...
  first_at         timestamptz,
  last_pos         timestamptz,                                          -- ... and the newest one
  last_at          timestamptz not null,
  batches          integer not null default 0,
  ahead_from       timestamptz,                                          -- newer values sent beside the backlog start here
  done_at          timestamptz,
  constraint connection_catch_up_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
create unique index connection_catch_up_open_idx on connection_catch_up (connection_id) where done_at is null;
create index connection_catch_up_conn_idx on connection_catch_up (connection_id, reconnected_at desc);
create index connection_catch_up_tenant_idx on connection_catch_up (tenant_id);

alter table connection_catch_up enable row level security;
create policy tenant_isolation on connection_catch_up for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
