-- 0045 Live plant connections (brief 113). Additive only.
--
--  * connection: one live, read-only source for one line: kind (opcua | mqtt | sql | pi | canary | mes_rest |
--    mes_sql), an endpoint LABEL (a name a person recognises, never a URL with credentials: secrets stay in the
--    collector's local config), status (draft -> tested -> mapped -> on | off), last_seen, the newest health
--    summary, the newest browse result (capped by the app) and its automation rules ({open_incident_on_fault}).
--  * signal_map: a tag / topic / column of the connection mapped to one machine of the line and one role
--    (run_state | good_count | reject_count | fault_code | speed), with params (state values, ideal cycle time,
--    fault code texts, planned codes) and who confirmed it. A person confirms every row; names only suggest.
--  * connection_event: the connection's health log (tested, browsed, mapped, turned on / off, down, up ...).
--  * connection_signal: raw values the collector read, kept so every KPI traces back to them and a person can
--    preview events before turning a connection on. Deduped on (connection, address, ts).
--  * downtime_event and production_run gain connection_id + trace: rows built from a connection's signals by
--    rules.signals (source 'connection' on downtime_event). Brief 75's KPI reads use them unchanged, so a
--    connected line shows OEE and downtime with no file import.
-- Read-only toward plant systems: these rows are copies of values read from the plant. Nothing here is ever
-- written back to a PLC, SCADA, historian or MES. Tenant tables with the usual RLS policy.

create table connection (
  id               uuid primary key,                                     -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  kind             text not null check (kind in ('opcua', 'mqtt', 'sql', 'pi', 'canary', 'mes_rest', 'mes_sql')),
  endpoint_label   text not null check (char_length(endpoint_label) between 1 and 200),
  status           text not null default 'draft' check (status in ('draft', 'tested', 'mapped', 'on', 'off')),
  last_seen        timestamptz,
  health           jsonb not null default '{}'::jsonb,
  browse           jsonb not null default '[]'::jsonb,                    -- [{address, name}], capped by the app
  automation       jsonb not null default '{}'::jsonb,                    -- {open_incident_on_fault: false}
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint connection_tenant_id_uniq unique (tenant_id, id),
  constraint connection_browse_array check (jsonb_typeof(browse) = 'array'),
  constraint connection_health_object check (jsonb_typeof(health) = 'object'),
  constraint connection_automation_object check (jsonb_typeof(automation) = 'object')
);
create index connection_line_idx on connection (line_id);
create index connection_tenant_idx on connection (tenant_id, id);
create index connection_created_by_idx on connection (created_by);

alter table connection enable row level security;
create policy tenant_isolation on connection for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table signal_map (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  address          text not null check (char_length(address) between 1 and 500),
  machine_id       uuid not null references machine(id) on delete cascade,
  role             text not null check (role in ('run_state', 'good_count', 'reject_count', 'fault_code', 'speed')),
  params           jsonb not null default '{}'::jsonb,
  confirmed_by     uuid references auth.users(id) on delete set null,
  confirmed_at     timestamptz not null default now(),
  last_value       text check (last_value is null or char_length(last_value) <= 200),
  last_seen        timestamptz,
  constraint signal_map_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade,
  constraint signal_map_address_uniq unique (connection_id, address),
  constraint signal_map_machine_role_uniq unique (connection_id, machine_id, role),
  constraint signal_map_params_object check (jsonb_typeof(params) = 'object')
);
create index signal_map_machine_idx on signal_map (machine_id);
create index signal_map_tenant_idx on signal_map (tenant_id);
create index signal_map_confirmed_by_idx on signal_map (confirmed_by);

alter table signal_map enable row level security;
create policy tenant_isolation on signal_map for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table connection_event (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  kind             text not null check (kind in ('created', 'tested', 'test_failed', 'browsed', 'mapped', 'on', 'off',
                                                 'down', 'up', 'degraded', 'automation')),
  detail           jsonb not null default '{}'::jsonb,
  at               timestamptz not null default now(),
  constraint connection_event_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade,
  constraint connection_event_detail_object check (jsonb_typeof(detail) = 'object')
);
create index connection_event_conn_idx on connection_event (connection_id, at desc);
create index connection_event_tenant_idx on connection_event (tenant_id);

alter table connection_event enable row level security;
create policy tenant_isolation on connection_event for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table connection_signal (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  connection_id    uuid not null,
  address          text not null check (char_length(address) between 1 and 500),
  ts               timestamptz not null,
  value_num        double precision,
  value_text       text check (value_text is null or char_length(value_text) <= 200),
  received_at      timestamptz not null default now(),
  constraint connection_signal_connection_fk foreign key (tenant_id, connection_id)
    references connection (tenant_id, id) on delete cascade
);
create unique index connection_signal_uidx on connection_signal (connection_id, address, ts);
create index connection_signal_ts_idx on connection_signal (connection_id, ts);
create index connection_signal_tenant_idx on connection_signal (tenant_id);

alter table connection_signal enable row level security;
create policy tenant_isolation on connection_signal for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- Rows built from a connection's signals, read by brief 75's KPIs like imported ones.
alter table downtime_event drop constraint downtime_event_source_check;
alter table downtime_event add constraint downtime_event_source_check
  check (source = any (array['file', 'opcua', 'mqtt', 'connection']));
alter table downtime_event add column connection_id uuid references connection(id) on delete cascade;
alter table downtime_event add column trace jsonb;
create index downtime_event_connection_idx on downtime_event (connection_id, started_at) where connection_id is not null;

alter table production_run add column connection_id uuid references connection(id) on delete cascade;
alter table production_run add column trace jsonb;
create index production_run_connection_idx on production_run (connection_id, started_at) where connection_id is not null;
