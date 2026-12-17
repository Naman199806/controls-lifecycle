-- 0240 Alerts people trust (brief 240). Additive only: nothing is dropped, renamed or made stricter for old rows.
--
--  * alert_event gains a state (open -> acknowledged -> resolved), an occurrence count (the same rule on the same line
--    and machine inside the window is ONE alert with a count), the number that tripped it and its threshold, a
--    chattering flag, and the one-time escalation to the owner's manager (escalated_to_manager_at is the "at most once").
--  * alert_fire: one row per raw rule hit (unique per fact), so chattering and health are counted, not guessed.
--  * alert_mute / alert_mute_audit: a mute needs a reason and an end; every mute and unmute is written to the audit.
--  * alert_line_setting: per line, thresholds, quiet windows by shift, the dedupe window and the chatter limit.
-- Read-only toward plant systems: these are Racklore's own notifications. Alerts are visible tenant-wide for the health
-- page (plant operations facts, not personal data); only the recipient can acknowledge or resolve their own.

alter table alert_event
  add column state text not null default 'open' check (state in ('open', 'acknowledged', 'resolved')),
  add column occurrence_count integer not null default 1 check (occurrence_count between 1 and 1000000),
  add column last_fired_at timestamptz,
  add column machine_id uuid references machine(id) on delete set null,
  add column trip_value numeric(14, 3),
  add column threshold_value numeric(14, 3),
  add column chattering boolean not null default false,
  add column resolved_at timestamptz,
  add column escalated_to_manager_at timestamptz,
  add column escalated_to_user uuid references auth.users(id) on delete set null;

update alert_event set state = 'acknowledged' where acknowledged_at is not null and state = 'open';
update alert_event set last_fired_at = created_at where last_fired_at is null;

create index alert_event_machine_idx on alert_event (machine_id);
create index alert_event_state_idx on alert_event (tenant_id, state, created_at);
create index alert_event_escalated_to_idx on alert_event (escalated_to_user);
-- the health page reads every recipient's alerts of the tenant
create policy tenant_health_read on alert_event for select to authenticated
  using (tenant_id in (select my_tenant_ids()));

create table alert_fire (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  machine_id  uuid references machine(id) on delete set null,
  kind        text not null check (kind in ('line_down', 'oee_below_target', 'unapproved_plc_change',
                                            'review_waiting', 'critical_spare_below_min')),
  fact_key    text not null check (char_length(fact_key) between 1 and 300),
  fired_at    timestamptz not null,
  muted       boolean not null default false,
  absorbed    uuid[] not null default '{}',   -- people whose open alert already counted this fire
  created_at  timestamptz not null default now(),
  constraint alert_fire_once unique (tenant_id, fact_key)
);
create index alert_fire_rule_idx on alert_fire (tenant_id, line_id, kind, fired_at desc);
create index alert_fire_line_idx on alert_fire (line_id);
create index alert_fire_machine_idx on alert_fire (machine_id);

alter table alert_fire enable row level security;
create policy tenant_isolation on alert_fire for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table alert_mute (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  kind        text check (kind is null or kind in ('line_down', 'oee_below_target', 'unapproved_plc_change',
                                                   'review_waiting', 'critical_spare_below_min')),
  muted_by    uuid not null references auth.users(id) on delete cascade,
  reason      text not null check (char_length(btrim(reason)) between 3 and 200),
  muted_at    timestamptz not null default now(),
  muted_until timestamptz not null,
  ended_at    timestamptz,
  constraint alert_mute_ends_later check (muted_until > muted_at)
);
create unique index alert_mute_active_uidx on alert_mute (tenant_id, line_id, coalesce(kind, '*')) where ended_at is null;
create index alert_mute_line_idx on alert_mute (line_id);
create index alert_mute_by_idx on alert_mute (muted_by);

alter table alert_mute enable row level security;
create policy tenant_isolation on alert_mute for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table alert_mute_audit (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  kind        text,
  action      text not null check (action in ('mute', 'unmute')),
  actor       uuid not null references auth.users(id) on delete cascade,
  reason      text not null check (char_length(reason) <= 200),
  muted_until timestamptz,
  at          timestamptz not null default now()
);
create index alert_mute_audit_line_idx on alert_mute_audit (tenant_id, line_id, at desc);
create index alert_mute_audit_line_fk_idx on alert_mute_audit (line_id);
create index alert_mute_audit_actor_idx on alert_mute_audit (actor);

alter table alert_mute_audit enable row level security;
-- append and read only: nobody edits or deletes the audit
create policy tenant_read on alert_mute_audit for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy own_append on alert_mute_audit for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and actor = auth.uid());

create table alert_line_setting (
  tenant_id                 uuid not null references tenant(id) on delete cascade,
  line_id                   uuid not null references line(id) on delete cascade,
  dedupe_window_minutes     integer not null default 30 check (dedupe_window_minutes between 1 and 1440),
  chatter_limit_per_hour    integer not null default 5 check (chatter_limit_per_hour between 1 and 600),
  manager_escalate_minutes  integer not null default 60 check (manager_escalate_minutes between 1 and 10080),
  utc_offset_minutes        integer not null default 0 check (utc_offset_minutes between -840 and 840),
  thresholds                jsonb not null default '{}'::jsonb check (jsonb_typeof(thresholds) = 'object'),
  quiet_windows             jsonb not null default '[]'::jsonb check (jsonb_typeof(quiet_windows) = 'array'),
  updated_by                uuid references auth.users(id) on delete set null,
  updated_at                timestamptz not null default now(),
  primary key (tenant_id, line_id)
);
create index alert_line_setting_line_idx on alert_line_setting (line_id);
create index alert_line_setting_by_idx on alert_line_setting (updated_by);

alter table alert_line_setting enable row level security;
create policy tenant_isolation on alert_line_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
