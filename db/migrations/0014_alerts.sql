-- Alerts and the weekly digest (brief 56). Additive only.
--
--  * alert_state: the last value the alert scan saw for each watched subject
--    ("lifecycle:<device_id>", "spare:<storeroom_id>:<catalog>", "risk:<device_id>").
--    An alert fires only when a known subject changes; the first scan is a silent baseline.
--  * alert: one row per change, tenant-wide. Lifecycle alerts come from confirmed catalog
--    records only and carry the record's source_url. Risk alerts name the weights version.
--  * alert_read: per-user read receipts (unread count = alerts without a receipt for you).
--  * alert_preference: per-user digest opt-out. Readable by the tenant (the digest job needs
--    it); each person can only write their own row.
--  * alert_digest: one row per person per week, so a retried digest job never sends twice.
-- Read-only toward plant systems: nothing here is written back to a PLC, MES or CMMS.

create table alert_state (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  subject     text not null check (length(subject) between 1 and 300),
  value       text not null check (length(value) <= 100),
  updated_at  timestamptz not null default now(),
  primary key (tenant_id, subject)
);

alter table alert_state enable row level security;
create policy tenant_isolation on alert_state for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table alert (
  id              uuid primary key,                      -- UUIDv7 from the app (newest sorts last)
  tenant_id       uuid not null references tenant(id) on delete cascade,
  kind            text not null check (kind in ('lifecycle_change', 'spare_zero', 'risk_threshold')),
  subject         text not null check (length(subject) between 1 and 300),
  title           text not null check (length(title) between 1 and 300),
  body            text not null check (length(body) <= 2000),
  old_value       text check (length(old_value) <= 100),
  new_value       text not null check (length(new_value) <= 100),
  catalog_number  text check (length(catalog_number) <= 120),
  device_id       uuid references device(id) on delete set null,
  machine_id      uuid references machine(id) on delete set null,
  storeroom_id    uuid references storeroom(id) on delete set null,
  source_url      text check (source_url is null or source_url ~* '^https?://'),
  source_note     text check (length(source_note) <= 300),
  created_at      timestamptz not null default now(),
  constraint alert_lifecycle_cites_source check (kind <> 'lifecycle_change' or source_url is not null)
);
create index alert_tenant_id_idx on alert (tenant_id, id desc);
create index alert_tenant_created_idx on alert (tenant_id, created_at desc);
create index alert_device_idx on alert (device_id);
create index alert_machine_idx on alert (machine_id);
create index alert_storeroom_idx on alert (storeroom_id);

alter table alert enable row level security;
create policy tenant_isolation on alert for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table alert_read (
  alert_id   uuid not null references alert(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  read_at    timestamptz not null default now(),
  primary key (alert_id, user_id)
);
create index alert_read_user_idx on alert_read (user_id, tenant_id);
create index alert_read_tenant_idx on alert_read (tenant_id);

alter table alert_read enable row level security;
create policy own_receipts on alert_read for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create table alert_preference (
  tenant_id       uuid not null references tenant(id) on delete cascade,
  user_id         uuid not null references auth.users(id) on delete cascade,
  digest_opt_out  boolean not null default false,
  updated_at      timestamptz not null default now(),
  primary key (tenant_id, user_id)
);
create index alert_preference_user_idx on alert_preference (user_id);

alter table alert_preference enable row level security;
create policy tenant_read on alert_preference for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy own_insert on alert_preference for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
create policy own_update on alert_preference for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());

create table alert_digest (
  tenant_id    uuid not null references tenant(id) on delete cascade,
  user_id      uuid not null references auth.users(id) on delete cascade,
  week_start   date not null,
  alert_count  integer not null check (alert_count >= 0),
  sent_at      timestamptz not null default now(),
  primary key (tenant_id, user_id, week_start)
);
create index alert_digest_user_idx on alert_digest (user_id);

alter table alert_digest enable row level security;
create policy tenant_isolation on alert_digest for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- Digest recipients: members who have not opted out, with their sign-in email. auth.users is not
-- readable by service_role, so this runs as the migration owner. Only service_role may call it.
-- plpgsql, so the body is checked when called (auth.users.email exists on Supabase).
create or replace function alert_digest_recipients(p_tenant uuid)
returns table (user_id uuid, email text)
language plpgsql stable security definer set search_path = ''
as $$
begin
  return query
    select m.user_id, u.email::text
    from public.tenant_member m
    join auth.users u on u.id = m.user_id
    left join public.alert_preference p on p.tenant_id = m.tenant_id and p.user_id = m.user_id
    where m.tenant_id = p_tenant and coalesce(p.digest_opt_out, false) = false
    order by m.user_id
    limit 1000;
end
$$;
revoke all on function alert_digest_recipients(uuid) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on function alert_digest_recipients(uuid) from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on function alert_digest_recipients(uuid) from authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function alert_digest_recipients(uuid) to service_role';
  end if;
end $$;
