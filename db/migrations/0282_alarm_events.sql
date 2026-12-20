-- 0282 HMI alarms and operator events, live (brief 282). Additive only; downtime_event and stop_reason are not altered.
--
--  * alarm_event: append-only log of what an HMI / SCADA alarm journal said: an alarm was raised, acknowledged or
--    cleared, with the alarm text the operator saw. One row per event; event_id is a hash of (source, key, kind, time),
--    so a collector re-read after a restart stores nothing twice. Occurrences (raise -> ack -> clear) and the ISA-18.2
--    numbers are computed from these rows by fixed rules (store.alarm_rules), never by a model.
--  * alarm_reason_map: confirmed pairs (alarm text -> loss-tree reason) with a count. A pair is used for a suggestion
--    only after enough confirmations and a clear majority (store.alarm_rules.pick_reason).
--  * alarm_suggestion: for one stop, the first-out alarm at its start and the reason it suggests. A person confirms it,
--    changes it, or dismisses it; confirmed and changed pairs train alarm_reason_map. The stop itself and its
--    stop_reason rows are never written from here.
-- Tenant RLS like every tenant table. Read-only toward plant systems: nothing here writes to a PLC, HMI, MES or CMMS,
-- and nothing acknowledges an alarm.

create table alarm_event (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  machine_id  uuid not null references machine(id) on delete cascade,
  event_id    text not null check (char_length(event_id) between 8 and 64),
  source      text not null check (source in ('opcua_ac', 'ignition', 'factorytalk', 'wincc', 'csv')),
  alarm_key   text not null check (char_length(alarm_key) between 1 and 200),
  kind        text not null check (kind in ('raised', 'acked', 'cleared')),
  ts          timestamptz not null,
  alarm_text  text not null default '' check (char_length(alarm_text) <= 300),
  severity    integer check (severity is null or severity between 0 and 10000),
  area        text not null default '' check (char_length(area) <= 200),
  created_at  timestamptz not null default now()
);
create unique index alarm_event_uidx on alarm_event (tenant_id, machine_id, event_id);
create index alarm_event_machine_ts_idx on alarm_event (tenant_id, machine_id, ts);

create table alarm_reason_map (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  machine_id       uuid not null references machine(id) on delete cascade,
  text_key         text not null check (char_length(text_key) between 1 and 300),
  reason_id        text not null check (char_length(reason_id) between 1 and 80),
  reason_label     text not null check (char_length(reason_label) between 1 and 200),
  confirmed_count  integer not null default 1 check (confirmed_count >= 1),
  last_confirmed   timestamptz not null default now()
);
create unique index alarm_reason_map_uidx on alarm_reason_map (tenant_id, machine_id, text_key, reason_id);

create table alarm_suggestion (
  id                uuid primary key,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  stop_id           uuid not null references downtime_event(id) on delete cascade,
  machine_id        uuid not null references machine(id) on delete cascade,
  alarm_key         text not null check (char_length(alarm_key) between 1 and 200),
  alarm_text        text not null default '' check (char_length(alarm_text) <= 300),
  alarm_raised_at   timestamptz not null,
  suggested_reason_id     text check (suggested_reason_id is null or char_length(suggested_reason_id) <= 80),
  suggested_reason_label  text check (suggested_reason_label is null or char_length(suggested_reason_label) <= 200),
  state             text not null default 'pending' check (state in ('pending', 'confirmed', 'changed', 'dismissed')),
  final_reason_id   text check (final_reason_id is null or char_length(final_reason_id) <= 80),
  decided_by        uuid references auth.users(id) on delete set null,
  decided_at        timestamptz,
  created_at        timestamptz not null default now()
);
create unique index alarm_suggestion_stop_uidx on alarm_suggestion (tenant_id, stop_id);

alter table alarm_event enable row level security;
create policy tenant_isolation on alarm_event for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table alarm_reason_map enable row level security;
create policy tenant_isolation on alarm_reason_map for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table alarm_suggestion enable row level security;
create policy tenant_isolation on alarm_suggestion for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
