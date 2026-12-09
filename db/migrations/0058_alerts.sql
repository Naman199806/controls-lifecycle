-- 0058 Line owner on the phone: alert rules, push subscriptions, alert events (brief 129). Additive only.
--
--  * alert_rule: one row per person, line and kind: threshold, channel, quiet hours (local HH:MM plus a UTC offset),
--    escalate-after minutes and a daily cap. Decided by rules.alerting, a fixed rule. Defaults per role live in the
--    rule module, not here: no row = the role's default.
--  * push_subscription: a browser's Web Push endpoint for one person. Private to that person.
--  * alert_event: every alert that was sent to a person (and its escalation). unique (tenant, recipient, event_key) is
--    the "never more than one alert per event" guarantee in the database. Written by the worker (service role); a
--    person reads and acknowledges only their own.
-- Read-only toward the plant: an alert reads production, review and PLC-version facts; it writes nothing back.

create table alert_rule (
  id                      uuid primary key,
  tenant_id               uuid not null references tenant(id) on delete cascade,
  line_id                 uuid not null references line(id) on delete cascade,
  user_id                 uuid not null references auth.users(id) on delete cascade,
  kind                    text not null check (kind in ('line_down', 'oee_below_target', 'unapproved_plc_change',
                                                        'review_waiting', 'critical_spare_below_min')),
  threshold               numeric(10, 2) check (threshold is null or threshold >= 0),
  enabled                 boolean not null default true,
  channel                 text not null default 'push' check (channel in ('push', 'in_app')),
  quiet_start             text check (quiet_start ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
  quiet_end               text check (quiet_end ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
  utc_offset_minutes      integer not null default 0 check (utc_offset_minutes between -840 and 840),
  escalate_after_minutes  integer not null default 15 check (escalate_after_minutes between 1 and 1440),
  daily_cap               integer not null default 10 check (daily_cap between 1 and 100),
  created_at              timestamptz not null default now(),
  updated_at              timestamptz not null default now(),
  constraint alert_rule_one unique (tenant_id, line_id, user_id, kind),
  constraint alert_rule_quiet_pair check ((quiet_start is null) = (quiet_end is null))
);
create index alert_rule_line_idx on alert_rule (tenant_id, line_id);
create index alert_rule_user_idx on alert_rule (user_id);
create index alert_rule_line_fk_idx on alert_rule (line_id);

alter table alert_rule enable row level security;
create policy tenant_read on alert_rule for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy own_insert on alert_rule for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
create policy own_update on alert_rule for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
create policy own_delete on alert_rule for delete to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create table push_subscription (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  endpoint    text not null check (char_length(endpoint) between 10 and 2000),
  p256dh      text not null check (char_length(p256dh) between 1 and 200),
  auth        text not null check (char_length(auth) between 1 and 100),
  user_agent  text check (user_agent is null or char_length(user_agent) <= 300),
  created_at  timestamptz not null default now(),
  constraint push_subscription_endpoint_uniq unique (endpoint)
);
create index push_subscription_user_idx on push_subscription (tenant_id, user_id);
create index push_subscription_user_fk_idx on push_subscription (user_id);

alter table push_subscription enable row level security;
create policy own_all on push_subscription for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create table alert_event (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  recipient_id     uuid not null references auth.users(id) on delete cascade,
  kind             text not null check (kind in ('line_down', 'oee_below_target', 'unapproved_plc_change',
                                                 'review_waiting', 'critical_spare_below_min')),
  event_key        text not null check (char_length(event_key) between 1 and 300),
  title            text not null check (char_length(title) between 1 and 300),
  detail           text not null default '' check (char_length(detail) <= 2000),
  deep_link        text not null default '' check (char_length(deep_link) <= 500),
  channel          text not null check (channel in ('push', 'in_app')),
  rule             text not null check (char_length(rule) <= 60),     -- the rules.alerting rule that decided
  source           text not null default '' check (char_length(source) <= 600),
  reason_note      text not null default '' check (char_length(reason_note) <= 200),
  escalated_from   text check (escalated_from is null or char_length(escalated_from) <= 300),
  push_status      text not null default 'pending' check (push_status in ('pending', 'sent', 'failed', 'none')),
  created_at       timestamptz not null default now(),
  acknowledged_at  timestamptz,
  constraint alert_event_once unique (tenant_id, recipient_id, event_key)
);
create index alert_event_recipient_idx on alert_event (tenant_id, recipient_id, created_at desc, id desc);
create index alert_event_line_idx on alert_event (line_id, kind, created_at desc);
create index alert_event_open_idx on alert_event (tenant_id, created_at) where acknowledged_at is null;
create index alert_event_recipient_fk_idx on alert_event (recipient_id);

alter table alert_event enable row level security;
create policy recipient_read on alert_event for select to authenticated
  using (tenant_id in (select my_tenant_ids()) and recipient_id = auth.uid());
create policy recipient_ack on alert_event for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and recipient_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and recipient_id = auth.uid());
