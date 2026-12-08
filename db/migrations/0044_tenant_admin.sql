-- 0044 Pilot hardening (brief 111): SSO settings, tenant export and deletion requests, line-scale indexes.
-- Additive only. Read-only toward the plant: nothing here touches a PLC, MES or CMMS.
--
--  * tenant_sso_config: one identity provider per tenant (Microsoft Entra ID = Supabase provider 'azure',
--    Google Workspace = 'google'), the company email domain, and "SSO required". Members read it; only
--    owners/admins (my_admin_tenant_ids(), 0037) write it. A domain belongs to one tenant at most.
--    sso_discover(domain) is the only pre-sign-in lookup: provider + enforced, never the tenant id.
--  * export_request: an admin's full tenant export (pending -> ready | failed). The zip lives in object
--    storage (storage_ref); the download link is signed by the API and expires at expires_at.
--  * deletion_request: an admin asks to delete the tenant. The database fixes the hold at 7 days from
--    now (members cannot shorten it); the admin may cancel while pending; only the service role executes.
--  * tenant_deletion_log: proof of deletion that outlives the tenant (no FK, no tenant data, service only).
--  * All three request tables are audited by audit_row_change() (0035).
--  * Indexes for the line-scale budgets (tests/perf): work orders by machine and date, production runs and
--    downtime events by line and time are already indexed (0019); work orders were not.

-- ---- SSO ---------------------------------------------------------------------------------------------
create table tenant_sso_config (
  tenant_id   uuid primary key references tenant(id) on delete cascade,
  provider    text not null check (provider in ('azure', 'google')),
  domain      text not null check (char_length(domain) between 3 and 253
                                   and domain = lower(domain)
                                   and domain ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'),
  enforced    boolean not null default false,
  updated_by  uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now()
);
create unique index tenant_sso_config_domain_uidx on tenant_sso_config (domain);
create index tenant_sso_config_updated_by_idx on tenant_sso_config (updated_by);

alter table tenant_sso_config enable row level security;
create policy member_read on tenant_sso_config for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_insert on tenant_sso_config for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids()));
create policy admin_update on tenant_sso_config for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));
create policy admin_delete on tenant_sso_config for delete to authenticated
  using (tenant_id in (select my_admin_tenant_ids()));

-- Pre-sign-in discovery: which provider a company domain uses, and whether it is required. Never returns
-- the tenant id or name, so the sign-in page leaks nothing but "this domain uses SSO".
create or replace function sso_discover(p_domain text) returns table (provider text, enforced boolean)
language plpgsql stable security definer set search_path = public as $$
begin
  -- belt and braces next to the revoke below: blanket grants must not let members enumerate domains
  if current_setting('role', true) in ('authenticated', 'anon') then
    raise exception 'sso_discover is for the service role only' using errcode = '42501';
  end if;
  return query select c.provider, c.enforced from tenant_sso_config c where c.domain = lower(p_domain);
end $$;
revoke all on function sso_discover(text) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on function sso_discover(text) from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on function sso_discover(text) from authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function sso_discover(text) to service_role';
  end if;
end $$;

-- ---- tenant export -----------------------------------------------------------------------------------
create table export_request (
  id            uuid primary key,                                     -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  requested_by  uuid references auth.users(id) on delete set null,
  status        text not null default 'pending' check (status in ('pending', 'ready', 'failed')),
  requested_at  timestamptz not null default now(),
  ready_at      timestamptz,
  expires_at    timestamptz,
  storage_ref   text check (storage_ref is null or char_length(storage_ref) <= 300),
  size_bytes    bigint check (size_bytes is null or size_bytes >= 0),
  table_count   integer check (table_count is null or table_count >= 0),
  file_count    integer check (file_count is null or file_count >= 0),
  error         text check (error is null or char_length(error) <= 300),
  downloads     integer not null default 0 check (downloads >= 0),
  constraint export_request_ready check (status <> 'ready' or (storage_ref is not null and ready_at is not null
                                                               and expires_at is not null)),
  constraint export_request_expiry check (expires_at is null
                                          or (ready_at is not null and expires_at <= ready_at + interval '7 days'))
);
create index export_request_tenant_idx on export_request (tenant_id, id desc);
create index export_request_requested_by_idx on export_request (requested_by);

alter table export_request enable row level security;
create policy admin_read on export_request for select to authenticated
  using (tenant_id in (select my_admin_tenant_ids()));
create policy admin_insert on export_request for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids()) and requested_by = auth.uid() and status = 'pending');
create policy admin_update on export_request for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));
-- no delete policy: requests go when the tenant goes

create or replace function export_request_guard() returns trigger
language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    new.requested_at := now();
    return new;
  end if;
  if new.id <> old.id or new.tenant_id <> old.tenant_id or new.requested_by is distinct from old.requested_by
     or new.requested_at <> old.requested_at then
    raise exception 'export_request identity cannot change' using errcode = 'P0001';
  end if;
  if old.status <> new.status and not (old.status = 'pending' and new.status in ('ready', 'failed')) then
    raise exception 'export_request: % -> % is not allowed', old.status, new.status using errcode = 'P0001';
  end if;
  if old.status = 'ready' and (new.storage_ref is distinct from old.storage_ref
                               or new.expires_at is distinct from old.expires_at) then
    raise exception 'a ready export cannot change' using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger export_request_guard before insert or update on export_request
  for each row execute function export_request_guard();

-- ---- tenant deletion ---------------------------------------------------------------------------------
create table deletion_request (
  id            uuid primary key,                                     -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  requested_by  uuid references auth.users(id) on delete set null,
  reason        text not null check (char_length(reason) between 1 and 500),
  status        text not null default 'pending' check (status in ('pending', 'cancelled', 'executed')),
  requested_at  timestamptz not null default now(),
  hold_until    timestamptz not null,
  cancelled_by  uuid references auth.users(id) on delete set null,
  cancelled_at  timestamptz,
  constraint deletion_request_hold check (hold_until >= requested_at + interval '7 days'),
  constraint deletion_request_cancel check ((status = 'cancelled') = (cancelled_at is not null))
);
create unique index deletion_request_one_pending on deletion_request (tenant_id) where status = 'pending';
create index deletion_request_tenant_idx on deletion_request (tenant_id, id desc);
create index deletion_request_due_idx on deletion_request (hold_until) where status = 'pending';
create index deletion_request_requested_by_idx on deletion_request (requested_by);
create index deletion_request_cancelled_by_idx on deletion_request (cancelled_by);

alter table deletion_request enable row level security;
create policy admin_read on deletion_request for select to authenticated
  using (tenant_id in (select my_admin_tenant_ids()));
create policy admin_insert on deletion_request for insert to authenticated
  with check (tenant_id in (select my_admin_tenant_ids()) and requested_by = auth.uid() and status = 'pending');
create policy admin_update on deletion_request for update to authenticated
  using (tenant_id in (select my_admin_tenant_ids()))
  with check (tenant_id in (select my_admin_tenant_ids()));

create or replace function deletion_request_guard() returns trigger
language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    -- the database owns the clock: a member cannot back-date the request or shorten the hold
    new.requested_at := now();
    new.hold_until := greatest(new.hold_until, now() + interval '7 days');
    return new;
  end if;
  if new.id <> old.id or new.tenant_id <> old.tenant_id or new.requested_by is distinct from old.requested_by
     or new.requested_at <> old.requested_at or new.reason <> old.reason then
    raise exception 'deletion_request identity cannot change' using errcode = 'P0001';
  end if;
  if new.hold_until < old.hold_until then
    raise exception 'the deletion hold cannot be shortened' using errcode = 'P0001';
  end if;
  if old.status <> new.status then
    if old.status <> 'pending' then
      raise exception 'deletion_request: % is final', old.status using errcode = 'P0001';
    end if;
    if new.status = 'executed' and current_setting('role', true) = 'authenticated' then
      raise exception 'only the service role executes a deletion' using errcode = '42501';
    end if;
  end if;
  return new;
end $$;
create trigger deletion_request_guard before insert or update on deletion_request
  for each row execute function deletion_request_guard();

-- Proof of deletion. Written by the service role right before the tenant row is deleted; it keeps no
-- tenant data beyond the id, the name and the row counts that were removed. Members never see it.
create table tenant_deletion_log (
  id                   uuid primary key,
  tenant_id            uuid not null,                                -- no FK: the tenant is gone
  tenant_name          text not null check (char_length(tenant_name) <= 200),
  deletion_request_id  uuid not null,
  requested_by         uuid,
  requested_at         timestamptz not null,
  executed_at          timestamptz not null default now(),
  row_counts           jsonb not null default '{}'::jsonb check (jsonb_typeof(row_counts) = 'object')
);
create index tenant_deletion_log_tenant_idx on tenant_deletion_log (tenant_id);
alter table tenant_deletion_log enable row level security;   -- no policies: service role only
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on tenant_deletion_log from authenticated';
  end if;
end $$;

-- ---- audit -------------------------------------------------------------------------------------------
create trigger audit_row_change after insert or update on tenant_sso_config
  for each row execute function audit_row_change();
create trigger audit_row_change after insert or update on export_request
  for each row execute function audit_row_change();
create trigger audit_row_change after insert or update on deletion_request
  for each row execute function audit_row_change();

-- ---- line-scale indexes (brief 111 perf budgets) -----------------------------------------------------
-- Troubleshoot and machine history read a machine's newest work orders; 0008 indexed machine_id alone,
-- so 50 000 work orders meant a sort per call.
create index if not exists work_order_machine_opened_idx on work_order (machine_id, opened_at desc nulls last);
-- Line overview: open incidents of one line, newest first.
create index if not exists incident_line_open_idx on incident (line_id, id desc) where status in ('open', 'monitoring');
