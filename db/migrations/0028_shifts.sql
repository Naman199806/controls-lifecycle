-- 0028 Shift handover and daily meeting (brief 93). Additive only. Line-first: every row belongs to one line.
--
--  * line_shift_calendar: one per line. Its shifts in local time ([{name, start "06:00", end "14:00"}], a shift
--    may cross midnight) in one IANA time zone, the planned good output per shift, and the fixed SQDC
--    thresholds the line sets ({max_safety_events, max_scrap_rate, max_spec_flags, min_attainment,
--    max_unplanned_minutes}). Shapes are checked by rules.shift before they are stored.
--  * shift_report: one per line and shift window (start_at). `sections` holds the facts built by fixed rules
--    (output vs plan, OEE and top losses, stops, incidents and handover notes, quality, process flags, parts,
--    open actions), each fact with a short id; `narrative` the AI's five cited lines (or a person's text);
--    `edits` the append-only list of what a person changed, with who and when. draft -> signed (outgoing lead)
--    -> acknowledged (incoming lead). A signed report is frozen: the app refuses edits and rebuilds, and a
--    trigger refuses any change to sections / narrative / lead notes / safety once signed_at is set.
--  * meeting_action: actions raised in the daily meeting, with owner, due date and SQDC category. When
--    linked to an incident action (brief 88, incident_action) it is the same action: the app reads and writes
--    status, owner and due date through the incident action.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS. Tenant tables with RLS; child
-- references carry tenant-scoped FKs where the parent has a (tenant_id, id) key.

create table line_shift_calendar (
  line_id          uuid primary key references line(id) on delete cascade,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  tz               text not null default 'UTC' check (char_length(tz) between 1 and 64),
  shifts           jsonb not null default '[]'::jsonb,
  planned_output   integer check (planned_output is null or planned_output >= 0),
  thresholds       jsonb not null default '{}'::jsonb,
  updated_by       uuid references auth.users(id) on delete set null,
  updated_at       timestamptz not null default now(),
  constraint line_shift_calendar_shifts_array check (jsonb_typeof(shifts) = 'array' and jsonb_array_length(shifts) <= 6),
  constraint line_shift_calendar_thresholds_object check (jsonb_typeof(thresholds) = 'object')
);
create index line_shift_calendar_tenant_idx on line_shift_calendar (tenant_id);
create index line_shift_calendar_updated_by_idx on line_shift_calendar (updated_by);

alter table line_shift_calendar enable row level security;
create policy tenant_isolation on line_shift_calendar for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table shift_report (
  id                uuid primary key,                           -- UUIDv7 from the app
  tenant_id         uuid not null references tenant(id) on delete cascade,
  line_id           uuid not null references line(id) on delete cascade,
  shift_name        text not null check (char_length(shift_name) between 1 and 40),
  shift_day         date not null,                              -- local production day the shift started on
  start_at          timestamptz not null,
  end_at            timestamptz not null,
  status            text not null default 'draft' check (status in ('draft', 'signed', 'acknowledged')),
  sections          jsonb not null default '{}'::jsonb,
  narrative         jsonb not null default '{}'::jsonb,         -- {origin, label, lines: [{text, cites}], dropped}
  narrative_status  text check (narrative_status is null or char_length(narrative_status) <= 40),
  model             text check (model is null or char_length(model) <= 200),
  lead_notes        text check (lead_notes is null or char_length(lead_notes) <= 4000),
  safety            jsonb not null default '{}'::jsonb,         -- {events: int, notes: str} as the lead reported
  edits             jsonb not null default '[]'::jsonb,         -- [{at, by, field, note}] append-only by the app
  built_at          timestamptz not null default now(),
  built_by          uuid references auth.users(id) on delete set null,
  signed_by         uuid references auth.users(id) on delete set null,
  signed_name       text check (signed_name is null or char_length(signed_name) between 1 and 120),
  signed_at         timestamptz,
  acknowledged_by   uuid references auth.users(id) on delete set null,
  acknowledged_name text check (acknowledged_name is null or char_length(acknowledged_name) between 1 and 120),
  acknowledged_at   timestamptz,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint shift_report_window check (end_at > start_at),
  constraint shift_report_one_per_shift unique (tenant_id, line_id, start_at),
  constraint shift_report_sections_object check (jsonb_typeof(sections) = 'object'),
  constraint shift_report_narrative_object check (jsonb_typeof(narrative) = 'object'),
  constraint shift_report_safety_object check (jsonb_typeof(safety) = 'object'),
  constraint shift_report_edits_array check (jsonb_typeof(edits) = 'array'),
  constraint shift_report_signed_has_time check (status = 'draft' or signed_at is not null),
  constraint shift_report_ack_has_time check (status <> 'acknowledged' or acknowledged_at is not null)
);
create index shift_report_line_idx on shift_report (tenant_id, line_id, start_at desc, id);
create index shift_report_line_fk_idx on shift_report (line_id);
create index shift_report_built_by_idx on shift_report (built_by);
create index shift_report_signed_by_idx on shift_report (signed_by);
create index shift_report_ack_by_idx on shift_report (acknowledged_by);

alter table shift_report enable row level security;
create policy tenant_isolation on shift_report for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- A signed report is a record of the shift: its content cannot change afterwards, for every role.
create or replace function shift_report_frozen_after_sign() returns trigger
language plpgsql as $$
begin
  if old.signed_at is not null and (
       new.sections is distinct from old.sections or new.narrative is distinct from old.narrative or
       new.lead_notes is distinct from old.lead_notes or new.safety is distinct from old.safety or
       new.start_at is distinct from old.start_at or new.end_at is distinct from old.end_at or
       new.signed_at is distinct from old.signed_at or new.signed_by is distinct from old.signed_by) then
    raise exception 'shift_report is signed: its content cannot change'
      using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger shift_report_frozen before update on shift_report
  for each row execute function shift_report_frozen_after_sign();

create table meeting_action (
  id                  uuid primary key,                         -- UUIDv7 from the app
  tenant_id           uuid not null references tenant(id) on delete cascade,
  line_id             uuid not null references line(id) on delete cascade,
  title               text not null check (char_length(title) between 1 and 300),
  category            text not null default 'other' check (category in ('safety', 'quality', 'delivery', 'cost', 'other')),
  owner_name          text check (owner_name is null or char_length(owner_name) between 1 and 120),
  owner_id            uuid references auth.users(id) on delete set null,
  due_on              date,
  status              text not null default 'open' check (status in ('open', 'done', 'cancelled')),
  problem_key         text check (problem_key is null or char_length(problem_key) <= 200),
  meeting_day         date not null,                            -- the meeting it was raised in
  incident_action_id  uuid references incident_action(id) on delete set null,
  shift_report_id     uuid references shift_report(id) on delete set null,
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  done_at             timestamptz,
  constraint meeting_action_done_has_time check (status <> 'done' or done_at is not null)
);
create index meeting_action_line_idx on meeting_action (tenant_id, line_id, id);
create index meeting_action_open_idx on meeting_action (tenant_id, line_id, due_on nulls last, id) where status = 'open';
create index meeting_action_line_fk_idx on meeting_action (line_id);
create index meeting_action_owner_idx on meeting_action (owner_id);
create index meeting_action_incident_action_idx on meeting_action (incident_action_id);
create unique index meeting_action_incident_action_uniq on meeting_action (tenant_id, line_id, incident_action_id)
  where incident_action_id is not null;
create index meeting_action_report_idx on meeting_action (shift_report_id);
create index meeting_action_created_by_idx on meeting_action (created_by);

alter table meeting_action enable row level security;
create policy tenant_isolation on meeting_action for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
