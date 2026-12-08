-- 0024 Live data sources: OPC UA and MQTT collectors (briefs 85, 86). Additive only.
--
--  * live_source: one row per tenant, machine and collector kind (opcua | mqtt). The tag map lists the
--    tags seen so far (tag -> unit), capped by the app; last_seen is the newest upload time so a settings
--    page can show whether a collector is alive; state / state_since hold the newest machine state.
--    Tenant table with the usual RLS policy.
--  * process_sample gains `source` (file | opcua | mqtt) and `live_source_id`: a live sample is told apart
--    from an imported historian export. Null source on old rows means a file import.
--  * downtime_event gains `source`, `live_source_id`, `live_state` (stopped | faulted) and `is_open`.
--    A live stop starts an open event (ended_at = started_at while open); the next `running` state closes
--    it. Imported rows keep source 'file' and is_open false, so brief 75's KPIs read them unchanged.
-- Read-only toward plant systems: these rows are copies of values read from an OPC UA server or an MQTT
-- broker. Nothing here is ever written back to a PLC, SCADA or MES.

create table live_source (
  id              uuid primary key,                                   -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  kind            text not null check (kind in ('opcua', 'mqtt')),
  machine_id      uuid not null references machine(id) on delete cascade,
  tag_map         jsonb not null default '{}'::jsonb,                 -- {tag: unit|null}, capped by the app
  last_seen       timestamptz,
  sample_count    bigint not null default 0 check (sample_count >= 0),
  event_count     bigint not null default 0 check (event_count >= 0),
  -- the newest machine state seen (brief 86's live view reads these; running/idle are not downtime rows)
  state           text check (state is null or state in ('running', 'stopped', 'faulted', 'idle')),
  state_since     timestamptz,
  state_reason_code text check (state_reason_code is null or char_length(state_reason_code) <= 100),
  state_reason_text text check (state_reason_text is null or char_length(state_reason_text) <= 500),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint live_source_machine_kind_uniq unique (tenant_id, machine_id, kind),
  constraint live_source_tenant_id_uniq unique (tenant_id, id)       -- target of tenant-scoped FKs
);
create index live_source_machine_idx on live_source (machine_id);
create index live_source_last_seen_idx on live_source (tenant_id, last_seen desc nulls last);

alter table live_source enable row level security;
create policy tenant_isolation on live_source for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- Provenance on the time series.
alter table process_sample add column source text
  check (source is null or source in ('file', 'opcua', 'mqtt'));
alter table process_sample add column live_source_id uuid references live_source(id) on delete set null;
create index process_sample_live_source_idx on process_sample (live_source_id) where live_source_id is not null;

-- Provenance and open/closed state on downtime events.
-- (written as `= any (array[...])` on purpose: store's unit test reads an `in (...)` check on a column
--  named source as the device-source list)
alter table downtime_event add column source text not null default 'file'
  constraint downtime_event_source_check check (source = any (array['file', 'opcua', 'mqtt']));
alter table downtime_event add column live_source_id uuid references live_source(id) on delete set null;
alter table downtime_event add column live_state text check (live_state is null or live_state in ('stopped', 'faulted'));
alter table downtime_event add column is_open boolean not null default false;
alter table downtime_event add constraint downtime_event_live_open
  check (not is_open or (source <> 'file' and live_state is not null));
create index downtime_event_live_source_idx on downtime_event (live_source_id) where live_source_id is not null;
-- At most one open live stop per machine and source: the next stop or `running` closes it.
create unique index downtime_event_open_uidx on downtime_event (tenant_id, machine_id, source) where is_open;
