-- 0244 Reports that send themselves (brief 244). Additive only.
--
--  * report_subscription: one person's subscription to one pack on one channel (email PDF, Teams or Slack), with the
--    day, local time and time zone it goes out. ``status`` is active, paused or unsubscribed. An unsubscribed row stays,
--    so an admin default never signs the person up again.
--  * report_default: what a plant admin switches on for a role (a department key, or '*' for everyone). The worker
--    turns a default into subscriptions for people who have no row for that pack and channel yet.
--  * report_send: the send log. One row per person, pack, channel and period (the unique key is what makes a repeated or
--    overlapping tick send once). status: pending, sent or failed; a retry sets it back to pending.
-- A pack is built as its recipient, through the org chart (can_see) and the access matrix; nothing here stores report
-- content, only that it was sent. Read-only toward the plant: nothing is written to a PLC, MES or CMMS.

create table report_subscription (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  pack_key    text not null check (pack_key in ('line_owner_weekly', 'department_weekly', 'plant_monthly', 'pilot_weekly')),
  channel     text not null check (channel in ('email', 'teams', 'slack')),
  weekday     smallint check (weekday between 0 and 6),            -- 0 = Monday (weekly packs)
  month_day   smallint check (month_day between 1 and 28),         -- monthly packs
  send_at     time not null default '07:00',                       -- local time of day
  tz          text not null default 'UTC',
  status      text not null default 'active' check (status in ('active', 'paused', 'unsubscribed')),
  source      text not null default 'self' check (source in ('self', 'default')),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (tenant_id, user_id, pack_key, channel)
);
create index report_subscription_user_idx on report_subscription (user_id);
create index report_subscription_active_idx on report_subscription (tenant_id) where status = 'active';

create table report_default (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  role_key    text not null check (role_key = '*' or char_length(role_key) between 1 and 40),
  pack_key    text not null check (pack_key in ('line_owner_weekly', 'department_weekly', 'plant_monthly', 'pilot_weekly')),
  channel     text not null check (channel in ('email', 'teams', 'slack')),
  weekday     smallint check (weekday between 0 and 6),
  month_day   smallint check (month_day between 1 and 28),
  send_at     time not null default '07:00',
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  unique (tenant_id, role_key, pack_key, channel)
);
create index report_default_created_by_idx on report_default (created_by);

create table report_send (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  subscription_id uuid references report_subscription(id) on delete set null,
  user_id         uuid not null references auth.users(id) on delete cascade,
  pack_key        text not null check (pack_key in ('line_owner_weekly', 'department_weekly', 'plant_monthly', 'pilot_weekly')),
  channel         text not null check (channel in ('email', 'teams', 'slack')),
  period_key      text not null check (char_length(period_key) between 1 and 20),
  status          text not null default 'pending' check (status in ('pending', 'sent', 'failed')),
  attempts        integer not null default 0 check (attempts >= 0),
  error           text check (char_length(error) <= 500),
  subject         text not null default '' check (char_length(subject) <= 300),
  size_bytes      integer check (size_bytes >= 0),
  scheduled_for   timestamptz not null default now(),
  sent_at         timestamptz,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (tenant_id, user_id, pack_key, channel, period_key),
  constraint report_send_sent_has_time check (status <> 'sent' or sent_at is not null)
);
create index report_send_tenant_created_idx on report_send (tenant_id, created_at desc);
create index report_send_user_idx on report_send (user_id);
create index report_send_subscription_idx on report_send (subscription_id);
create index report_send_pending_idx on report_send (tenant_id) where status = 'pending';

alter table report_subscription enable row level security;
alter table report_default enable row level security;
alter table report_send enable row level security;

create policy tenant_isolation on report_subscription for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on report_default for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on report_send for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
