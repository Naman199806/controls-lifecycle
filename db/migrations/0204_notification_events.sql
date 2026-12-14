-- 0204 Notifications that reach people (brief 204). Additive only: builds on 0042 (channels, deliveries, prefs).
--
--  * notification_channel: SMS joins email/Teams/Slack. A channel only sends once an admin has turned it on AND a test
--    message succeeded (tested_at). Saving new settings clears tested_at: a changed URL must be tested again.
--  * notification_setting: per plant settings (urgent safety items may ignore quiet hours: off unless the plant says so).
--  * notification_mode: per person and channel: everything | assigned (to me and escalations) | digest | off.
--    No row = the default (in_app everything, email assigned, others off). The SMS number is the person's own, here.
--  * notification_event: the hand-off from tickets, routing, escalation and the line book (briefs 203, 200, 202): one
--    row per thing that happened, with who it concerns. The worker turns each into deliveries, once.
--  * notification_delivery: kinds event / digest / test, channel sms, next_attempt_at for retry with backoff.
-- Secrets (SMTP password, SMS key) are never stored: config names an env var. Nothing here writes to a PLC, MES or CMMS.

alter table notification_channel drop constraint notification_channel_channel_check;
alter table notification_channel add constraint notification_channel_channel_check
  check (channel in ('email', 'teams', 'slack', 'sms'));
alter table notification_channel add column tested_at timestamptz;
alter table notification_channel add column last_test jsonb not null default '{}'::jsonb;
alter table notification_channel drop constraint notification_channel_no_password;
alter table notification_channel add constraint notification_channel_no_secret
  check (not (config ?| array['password', 'api_key', 'auth_token', 'token', 'secret']));
-- Channels that were working before this brief keep working: they count as tested.
update notification_channel set tested_at = updated_at where enabled and tested_at is null;

alter table notification_delivery drop constraint notification_delivery_kind_check;
alter table notification_delivery add constraint notification_delivery_kind_check
  check (kind in ('shift_end', 'line_daily', 'plant_weekly', 'my_work', 'alert', 'alert_digest', 'oem_monthly',
                  'event', 'digest', 'test'));
alter table notification_delivery drop constraint notification_delivery_channel_check;
alter table notification_delivery add constraint notification_delivery_channel_check
  check (channel in ('in_app', 'email', 'teams', 'slack', 'sms'));
alter table notification_delivery add column next_attempt_at timestamptz;
create index notification_delivery_due_idx on notification_delivery (next_attempt_at)
  where status = 'pending' and next_attempt_at is not null;

create table notification_setting (
  tenant_id            uuid primary key references tenant(id) on delete cascade,
  safety_ignores_quiet boolean not null default false,
  updated_by           uuid references auth.users(id) on delete set null,
  updated_at           timestamptz not null default now()
);
create index notification_setting_updated_by_idx on notification_setting (updated_by);
alter table notification_setting enable row level security;
create policy notification_setting_read on notification_setting for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy notification_setting_admin on notification_setting for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));

create table notification_mode (
  tenant_id  uuid not null,
  user_id    uuid not null,
  channel    text not null check (channel in ('in_app', 'email', 'teams', 'slack', 'sms')),
  mode       text not null check (mode in ('everything', 'assigned', 'digest', 'off')),
  phone      text check (phone is null or phone ~ '^\+[0-9]{7,15}$'),
  updated_at timestamptz not null default now(),
  primary key (tenant_id, user_id, channel),
  constraint notification_mode_member_fk foreign key (tenant_id, user_id)
    references tenant_member (tenant_id, user_id) on delete cascade,
  constraint notification_mode_in_app_not_off check (channel <> 'in_app' or mode <> 'off')
);
create index notification_mode_user_idx on notification_mode (user_id);
alter table notification_mode enable row level security;
create policy notification_mode_rw on notification_mode for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create table notification_event (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  event_type     text not null check (event_type in ('ticket_assigned', 'ticket_escalated', 'ticket_comment',
                                                      'ticket_status', 'signoff_requested', 'line_book_changed',
                                                      'safety_alert')),
  ref_kind       text not null default 'ticket' check (ref_kind in ('ticket', 'line_book', 'other')),
  ref_id         uuid,
  title          text not null check (char_length(title) between 1 and 200),
  link           text not null default '/' check (char_length(link) <= 300),
  restricted     boolean not null default false,
  urgent         boolean not null default false,       -- an urgent safety item (may ignore quiet hours if the plant says so)
  assigned_to    uuid[] not null default '{}' check (cardinality(assigned_to) <= 50),   -- named people: "assigned to me"
  escalation     boolean not null default false,
  audience       uuid[] not null default '{}' check (cardinality(audience) <= 500),     -- everyone else who follows it
  team_id        uuid references team(id) on delete set null,                           -- the team channel it is posted to
  actor_id       uuid references auth.users(id) on delete set null,
  created_at     timestamptz not null default now(),
  processed_at   timestamptz,
  dedupe_key     text not null check (char_length(dedupe_key) between 1 and 200)
);
create unique index notification_event_dedupe_uidx on notification_event (tenant_id, dedupe_key);
create index notification_event_open_idx on notification_event (tenant_id, created_at) where processed_at is null;
create index notification_event_team_idx on notification_event (team_id) where team_id is not null;
create index notification_event_actor_idx on notification_event (actor_id) where actor_id is not null;
alter table notification_event enable row level security;
-- A restricted ticket's title is in this table, so signed-in users never write it directly and never read restricted rows:
-- members add events through emit_notification_event (checks the caller belongs to the tenant); admins may read the
-- unrestricted ones; the worker (service role) reads them all.
create policy notification_event_admin_read on notification_event for select to authenticated
  using (tenant_id in (select my_admin_tenant_ids()) and not restricted);

create or replace function emit_notification_event(
  p_id uuid, p_tenant uuid, p_event_type text, p_ref_kind text, p_ref_id uuid, p_title text, p_link text,
  p_restricted boolean, p_urgent boolean, p_assigned uuid[], p_escalation boolean, p_audience uuid[], p_team uuid,
  p_actor uuid, p_dedupe text)
returns boolean
language plpgsql security definer set search_path = public
as $$
declare n integer;
begin
  if p_tenant not in (select my_tenant_ids()) then
    raise exception 'not a member of this tenant' using errcode = '42501';
  end if;
  insert into notification_event (id, tenant_id, event_type, ref_kind, ref_id, title, link, restricted, urgent,
                                  assigned_to, escalation, audience, team_id, actor_id, dedupe_key)
  values (p_id, p_tenant, p_event_type, p_ref_kind, p_ref_id, p_title, p_link, p_restricted, p_urgent,
          p_assigned, p_escalation, p_audience, p_team, p_actor, p_dedupe)
  on conflict (tenant_id, dedupe_key) do nothing;
  get diagnostics n = row_count;
  return n = 1;
end
$$;
revoke all on function emit_notification_event(uuid, uuid, text, text, uuid, text, text, boolean, boolean, uuid[],
                                               boolean, uuid[], uuid, uuid, text) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant execute on function emit_notification_event(uuid, uuid, text, text, uuid, text, text, boolean, boolean, uuid[], boolean, uuid[], uuid, uuid, text) to authenticated, service_role';
  end if;
end $$;

-- An owner/admin queues a test message to try a channel: the only delivery a signed-in user may insert.
create policy notification_delivery_test_insert on notification_delivery for insert to authenticated
  with check (kind = 'test' and tenant_id in (select my_admin_tenant_ids()));
