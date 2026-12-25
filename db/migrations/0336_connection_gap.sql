-- 0336 Nothing lost on a reconnect (brief 336). Additive only.
--
--  * connection_gap: a stretch the collector could not read after a dropped link and could not get back (the source
--    keeps no history, or forgot the subscription). The KPIs for it are worked out without it: it is neither running
--    nor stopped time, and the line's page and the trust label show it.
-- Read-only toward plant systems: nothing here is written to a PLC, SCADA, historian or MES. Tenant table, usual RLS.

create table connection_gap (
  id               uuid primary key,                                     -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  started_at       timestamptz not null,
  ended_at         timestamptz not null,
  reason           text not null check (char_length(reason) between 1 and 300),
  addresses        jsonb not null default '[]'::jsonb,
  reported_at      timestamptz not null default now(),
  constraint connection_gap_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade,
  constraint connection_gap_order check (ended_at > started_at),
  constraint connection_gap_once unique (connection_id, started_at),     -- a resend is the same gap
  constraint connection_gap_addresses_array check (jsonb_typeof(addresses) = 'array')
);
create index connection_gap_conn_idx on connection_gap (connection_id, ended_at desc);
create index connection_gap_tenant_idx on connection_gap (tenant_id);

alter table connection_gap enable row level security;
create policy tenant_isolation on connection_gap for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
