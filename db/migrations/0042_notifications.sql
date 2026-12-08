-- 0042 Scheduled reports and notifications (brief 109). Additive only.
--
--  * notification_pref: one row per member and kind (shift_end, line_daily, plant_weekly, my_work, alert) when the
--    member changed the default for their persona (brief 104). No row = the persona default; the app computes
--    that, not the DB. Channels (in_app, email, teams, slack), schedule text ("daily 18:00", "weekly mon 07:00"),
--    quiet hours (local time in tz) and enabled.
--  * notification_channel: per tenant outbound settings. email = SMTP host/port/sender (the password is NEVER
--    stored: config names an env var the worker reads); teams/slack = an incoming-webhook URL. Owners/admins only.
--  * notification_delivery: the delivery log (and the in-app inbox: channel in_app). One row per message per
--    channel, deduplicated by dedupe_key so a retried job never sends twice. Status: pending (an admin asked for
--    a retry), sent, failed, held (quiet hours or more than 5 alerts in an hour), bundled (folded into a digest).
--    OEM portal users (monthly OEM stats) are not tenant members: their rows carry oem_org_id instead.
--
-- Outbound only: nothing reads a reply back. Read-only toward the plant: nothing here touches a PLC, MES or CMMS.

create table notification_pref (
  tenant_id    uuid not null,
  user_id      uuid not null,
  kind         text not null check (kind in ('shift_end', 'line_daily', 'plant_weekly', 'my_work', 'alert')),
  enabled      boolean not null default true,
  channels     text[] not null default '{in_app}'
                 check (channels <@ array['in_app', 'email', 'teams', 'slack']::text[] and cardinality(channels) <= 4),
  schedule     text not null check (char_length(schedule) between 1 and 40),
  quiet_start  time,
  quiet_end    time,
  tz           text not null default 'UTC' check (char_length(tz) between 1 and 64),
  updated_by   uuid references auth.users(id) on delete set null,
  updated_at   timestamptz not null default now(),
  primary key (tenant_id, user_id, kind),
  constraint notification_pref_quiet_pair check ((quiet_start is null) = (quiet_end is null)),
  constraint notification_pref_member_fk foreign key (tenant_id, user_id)
    references tenant_member (tenant_id, user_id) on delete cascade
);
create index notification_pref_user_idx on notification_pref (user_id);
create index notification_pref_updated_by_idx on notification_pref (updated_by);

alter table notification_pref enable row level security;
-- A member reads and writes their own; owners/admins (my_admin_tenant_ids, 0037) read and write everyone's.
create policy notification_pref_rw on notification_pref for all to authenticated
  using (tenant_id in (select my_tenant_ids())
         and (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids())))
  with check (tenant_id in (select my_tenant_ids())
              and (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids())));

create table notification_channel (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  channel     text not null check (channel in ('email', 'teams', 'slack')),
  enabled     boolean not null default true,
  config      jsonb not null default '{}'::jsonb,
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now(),
  primary key (tenant_id, channel),
  constraint notification_channel_config_object check (jsonb_typeof(config) = 'object'),
  -- No secrets at rest beyond the webhook URL: an SMTP password is referenced by env var name only.
  constraint notification_channel_no_password check (not (config ? 'password'))
);
create index notification_channel_updated_by_idx on notification_channel (updated_by);

alter table notification_channel enable row level security;
create policy notification_channel_admin on notification_channel for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));

create table notification_delivery (
  id           uuid primary key,                                    -- UUIDv7 from the app
  tenant_id    uuid references tenant(id) on delete cascade,
  oem_org_id   uuid references oem_org(id) on delete cascade,
  user_id      uuid references auth.users(id) on delete cascade,    -- null: a team channel (Teams/Slack webhook)
  kind         text not null check (kind in ('shift_end', 'line_daily', 'plant_weekly', 'my_work', 'alert',
                                             'alert_digest', 'oem_monthly')),
  channel      text not null check (channel in ('in_app', 'email', 'teams', 'slack')),
  dedupe_key   text not null check (char_length(dedupe_key) between 1 and 300),
  subject      text not null check (char_length(subject) between 1 and 300),
  body         text not null default '' check (char_length(body) <= 20000),
  data         jsonb not null default '{}'::jsonb,                  -- figures with ids and sources, refs
  status       text not null default 'sent' check (status in ('pending', 'sent', 'failed', 'held', 'bundled')),
  attempts     integer not null default 0 check (attempts between 0 and 100),
  error        text check (error is null or char_length(error) <= 500),
  created_at   timestamptz not null default now(),
  sent_at      timestamptz,
  read_at      timestamptz,
  constraint notification_delivery_owner check (num_nonnulls(tenant_id, oem_org_id) = 1),
  constraint notification_delivery_data_object check (jsonb_typeof(data) = 'object'),
  constraint notification_delivery_sent_has_time check (status <> 'sent' or sent_at is not null)
);
create unique index notification_delivery_dedupe_uidx on notification_delivery (dedupe_key);
create index notification_delivery_tenant_idx on notification_delivery (tenant_id, id) where tenant_id is not null;
create index notification_delivery_user_idx on notification_delivery (user_id, channel, id);
create index notification_delivery_oem_idx on notification_delivery (oem_org_id) where oem_org_id is not null;
create index notification_delivery_status_idx on notification_delivery (tenant_id, status) where status <> 'sent';

alter table notification_delivery enable row level security;
-- Admins read the whole tenant log and may queue a retry; every user reads and marks read their own rows.
-- Inserts come from the worker (service role) only.
create policy notification_delivery_read on notification_delivery for select to authenticated
  using (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids()));
create policy notification_delivery_update on notification_delivery for update to authenticated
  using (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids()))
  with check (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids()));

-- Recipients for the worker (service role): members with sign-in email, tenant role and persona.
-- auth.users is not readable directly, hence SECURITY DEFINER; only the service role may call it.
create or replace function notification_recipients(p_tenant uuid)
returns table (user_id uuid, email text, role text, persona text)
language plpgsql stable security definer set search_path = ''
as $$
begin
  return query
    select m.user_id, u.email::text, m.role::text, p.persona::text
    from public.tenant_member m
    join auth.users u on u.id = m.user_id
    left join public.member_profile p on p.tenant_id = m.tenant_id and p.user_id = m.user_id
    where m.tenant_id = p_tenant
    order by m.user_id
    limit 1000;
end
$$;
revoke all on function notification_recipients(uuid) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on function notification_recipients(uuid) from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on function notification_recipients(uuid) from authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function notification_recipients(uuid) to service_role';
  end if;
end $$;

-- OEM portal users (monthly OEM stats) with sign-in email, for the worker (service role) only.
create or replace function notification_oem_recipients()
returns table (oem_org_id uuid, org_name text, user_id uuid, email text)
language plpgsql stable security definer set search_path = ''
as $$
begin
  return query
    select o.id, o.name::text, m.user_id, u.email::text
    from public.oem_member m
    join public.oem_org o on o.id = m.oem_org_id and o.status = 'active'
    join auth.users u on u.id = m.user_id
    order by o.id, m.user_id
    limit 5000;
end
$$;
revoke all on function notification_oem_recipients() from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on function notification_oem_recipients() from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on function notification_oem_recipients() from authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function notification_oem_recipients() to service_role';
  end if;
end $$;
