-- 0027 Lineside HMI integration (brief 91). Additive only.
--
--  * live_watch_tag: tags a collector should subscribe to on top of its configured map (the watch-list
--    contract: brief 91 owns it, brief 92 adds rows through store.live_watch). Values come back through
--    the existing POST /collector/samples. One row per tenant, machine and tag; expires_at null = keep.
--  * alarm_map: one row per HMI alarm of a machine, read from an HMI alarm configuration export
--    (FactoryTalk View XML, WinCC alarm list, Weintek / Pro-face CSV): alarm number + text, the fault
--    code it means, its trigger tag and bit (or trigger value), and the file it came from. A person
--    confirms the map on the review screen (status proposed -> confirmed) before collectors decode it.
--  * hmi_view_token: view-only tokens for the lineside HMI page /hmi/{machine_id}?t=...; only the
--    sha256 of a token is stored (like api_key), each token is bound to one machine and can be revoked.
--    The view looks tokens up by hash as service_role, then reads as the token's creator under RLS.
--  * hmi_setting: per-machine HMI settings; auto_open_incident (default on) opens an incident on a new
--    live fault when none is open.
-- Read-only toward plant systems: nothing here is ever written to an HMI, PLC or OPC UA server.

create table live_watch_tag (
  id            uuid primary key,                                     -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  tag           text not null check (char_length(tag) between 1 and 200),
  reason        text not null check (reason in ('fault_trace', 'hmi', 'manual')),
  requested_by  uuid references auth.users(id) on delete set null,
  expires_at    timestamptz,
  created_at    timestamptz not null default now(),
  constraint live_watch_tag_uniq unique (tenant_id, machine_id, tag)
);
create index live_watch_tag_machine_idx on live_watch_tag (machine_id, expires_at);

alter table live_watch_tag enable row level security;
create policy tenant_isolation on live_watch_tag for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table alarm_map (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  machine_id     uuid not null references machine(id) on delete cascade,
  alarm_number   text not null check (char_length(alarm_number) between 1 and 100),
  alarm_text     text not null default '' check (char_length(alarm_text) <= 500),
  fault_code     text not null check (char_length(fault_code) between 1 and 100),
  tag            text check (tag is null or char_length(tag) <= 200),
  bit            smallint check (bit is null or bit between 0 and 63),
  trigger        text not null default 'bit' check (trigger in ('bit', 'value', 'digital', 'analog')),
  trigger_value  text check (trigger_value is null or char_length(trigger_value) <= 100),
  severity       integer,
  source_file    text not null check (char_length(source_file) between 1 and 255),
  source_format  text not null check (source_format in
                   ('factorytalk_view', 'factorytalk_ae', 'wincc', 'weintek', 'proface', 'generic')),
  source_row     integer check (source_row is null or source_row >= 0),
  status         text not null default 'proposed' check (status in ('proposed', 'confirmed')),
  confirmed_by   uuid references auth.users(id) on delete set null,
  confirmed_at   timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint alarm_map_number_uniq unique (tenant_id, machine_id, alarm_number),
  check (status = 'proposed' or confirmed_at is not null)
);
create index alarm_map_machine_idx on alarm_map (machine_id, status);
create index alarm_map_fault_idx on alarm_map (machine_id, fault_code);

alter table alarm_map enable row level security;
create policy tenant_isolation on alarm_map for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table hmi_view_token (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  machine_id    uuid not null references machine(id) on delete cascade,
  token_hash    text not null check (token_hash ~ '^[0-9a-f]{64}$'),
  prefix        text not null check (char_length(prefix) = 8),
  label         text check (label is null or char_length(label) <= 200),
  created_by    uuid references auth.users(id) on delete set null,
  created_at    timestamptz not null default now(),
  last_used_at  timestamptz,
  revoked_at    timestamptz
);
create unique index hmi_view_token_hash_uidx on hmi_view_token (token_hash);
create index hmi_view_token_machine_idx on hmi_view_token (tenant_id, machine_id, id);

alter table hmi_view_token enable row level security;
create policy tenant_isolation on hmi_view_token for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table hmi_setting (
  tenant_id           uuid not null references tenant(id) on delete cascade,
  machine_id          uuid not null references machine(id) on delete cascade,
  auto_open_incident  boolean not null default true,
  updated_by          uuid references auth.users(id) on delete set null,
  updated_at          timestamptz not null default now(),
  primary key (tenant_id, machine_id)
);
create index hmi_setting_machine_idx on hmi_setting (machine_id);

alter table hmi_setting enable row level security;
create policy tenant_isolation on hmi_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
