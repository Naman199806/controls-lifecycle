-- 0303 The customer owns their data (brief 303). Additive only.
--
--  * deletion_request: a SECOND owner/admin approves (approved_by, approved_at). Approval starts the 7-day hold from the
--    database's clock. No request can be marked executed without it, whoever asks.
--  * tenant_deletion_log: the signed deletion certificate.
--  * compliance_setting.photo_retention_days: null keeps photos.
-- Readings retention is ts_settings (0293), audit log retention compliance_setting (0035).

alter table deletion_request add column approved_by uuid references auth.users(id) on delete set null;
alter table deletion_request add column approved_at timestamptz;
create index deletion_request_approved_by_idx on deletion_request (approved_by);

create or replace function deletion_request_guard() returns trigger
language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    -- the database owns the clock: a member cannot back-date the request, shorten the hold or pre-approve
    new.requested_at := now();
    new.hold_until := greatest(new.hold_until, now() + interval '7 days');
    new.approved_by := null;
    new.approved_at := null;
    return new;
  end if;
  if new.id <> old.id or new.tenant_id <> old.tenant_id or new.requested_by is distinct from old.requested_by
     or new.requested_at <> old.requested_at or new.reason <> old.reason then
    raise exception 'deletion_request identity cannot change' using errcode = 'P0001';
  end if;
  if old.approved_at is null and new.approved_at is not null then
    if old.status <> 'pending' or new.status <> 'pending' then
      raise exception 'only a pending deletion can be approved' using errcode = 'P0001';
    end if;
    if new.approved_by is null or new.approved_by is not distinct from old.requested_by
       or (current_setting('role', true) = 'authenticated' and new.approved_by is distinct from auth.uid()) then
      raise exception 'a second owner or admin must approve a deletion' using errcode = '42501';
    end if;
    new.approved_at := now();
    new.hold_until := greatest(old.hold_until, now() + interval '7 days');
  elsif new.approved_at is distinct from old.approved_at
        or (new.approved_by is distinct from old.approved_by and new.approved_by is not null) then
    raise exception 'an approval cannot change' using errcode = 'P0001';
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
    if new.status = 'executed' and old.approved_at is null then
      raise exception 'a deletion needs the approval of a second person' using errcode = 'P0001';
    end if;
  end if;
  return new;
end $$;

alter table tenant_deletion_log add column approved_by   uuid;
alter table tenant_deletion_log add column approved_at   timestamptz;
alter table tenant_deletion_log add column files_removed integer check (files_removed >= 0);
alter table tenant_deletion_log add column certificate   jsonb check (jsonb_typeof(certificate) = 'object');
alter table tenant_deletion_log add column signature     text check (char_length(signature) <= 200);
alter table tenant_deletion_log add column public_key    text check (char_length(public_key) <= 100);

alter table compliance_setting add column photo_retention_days integer
  check (photo_retention_days between 30 and 3650);

-- Where the certificate is mailed. auth.users is not readable directly (as in 0014), and the addresses must be read
-- before the company is gone.
create or replace function deletion_certificate_recipients(p_request uuid) returns setof text
language plpgsql stable security definer set search_path = public as $$
begin
  if current_setting('role', true) in ('authenticated', 'anon') then
    raise exception 'deletion_certificate_recipients is for the service role only' using errcode = '42501';
  end if;
  return query select u.email::text from deletion_request d
                 join auth.users u on u.id in (d.requested_by, d.approved_by)
                where d.id = p_request and u.email is not null;
end $$;
revoke all on function deletion_certificate_recipients(uuid) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function deletion_certificate_recipients(uuid) to service_role';
  end if;
end $$;
