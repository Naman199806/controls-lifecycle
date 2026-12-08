-- 0035 Compliance pack (brief 101): audit trail, LOTO records, retention settings. Additive only.
--
--  * audit_log (exists since 0001, unused until now) gains who/what/where columns and becomes append-only:
--    members read and append their own tenant's rows; nobody updates; a delete is allowed only when it
--    cascades from a tenant delete (documented tenant deletion) or runs inside audit_purge_expired()
--    (retention, never shorter than one year). TRUNCATE is refused.
--  * audit_row_change(): one trigger function on the key tables (confirm/approve/reject, incident events,
--    report approvals, token and key creation, setting changes, LOTO). It copies only identifiers and a
--    whitelist of small columns (status, kind, role, version, ...), never free text, configs or hashes.
--    The API also writes one row per mutating request (api.core.audit): actor, route, target, request id.
--  * compliance_setting: per-tenant retention (audit log >= 365 days, LOTO records >= 365 days).
--  * loto_template: the energy sources of one machine (electrical, pneumatic, hydraulic, gravity, ...).
--  * loto_record: a digital lockout/tagout log entry: who locked, when, which energy sources, the
--    zero-energy verification, the release. It records what people did; it never controls equipment.
--    Records are never deleted by members and a released record cannot change.

-- ---- audit_log: more columns, append-only -----------------------------------------------------------
alter table audit_log
  add column if not exists source        text not null default 'app' check (source = any (array['api', 'db', 'app'])),
  add column if not exists line_id       uuid,
  add column if not exists machine_id    uuid,
  add column if not exists target_table  text check (target_table is null or char_length(target_table) <= 64),
  add column if not exists target_id     text check (target_id is null or char_length(target_id) <= 100),
  add column if not exists method        text check (method is null or method in ('POST', 'PUT', 'PATCH', 'DELETE')),
  add column if not exists route         text check (route is null or char_length(route) <= 300),
  add column if not exists status_code   integer check (status_code is null or status_code between 100 and 599),
  add column if not exists request_id    text check (request_id is null or char_length(request_id) <= 64);

alter table audit_log add constraint audit_log_action_len check (char_length(action) between 1 and 120);
alter table audit_log add constraint audit_log_detail_object check (detail is null or jsonb_typeof(detail) = 'object');

create index if not exists audit_log_line_idx on audit_log (tenant_id, line_id, id desc);
create index if not exists audit_log_id_desc_idx on audit_log (tenant_id, id desc);
create index if not exists audit_log_request_idx on audit_log (request_id);

-- 0001 gave audit_log the "for all" tenant_isolation policy; members may only read and append.
drop policy if exists tenant_isolation on audit_log;
create policy tenant_read on audit_log for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy tenant_append on audit_log for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and (user_id is null or user_id = auth.uid()));

create or replace function audit_log_append_only() returns trigger
language plpgsql as $$
begin
  -- A cascade from a tenant delete runs one trigger level down: documented tenant deletion.
  if tg_op = 'DELETE' and pg_trigger_depth() > 1 then
    return old;
  end if;
  -- Retention purge: only inside audit_purge_expired() (security definer, never the authenticated role).
  if tg_op = 'DELETE' and current_setting('app.audit_purge', true) = 'on' and current_user <> 'authenticated' then
    return old;
  end if;
  raise exception 'audit_log is append-only' using errcode = 'P0001';
end $$;

create trigger audit_log_append_only before update or delete on audit_log
  for each row execute function audit_log_append_only();

create or replace function audit_log_no_truncate() returns trigger
language plpgsql as $$
begin
  raise exception 'audit_log is append-only' using errcode = 'P0001';
end $$;

create trigger audit_log_no_truncate before truncate on audit_log
  for each statement execute function audit_log_no_truncate();

-- ---- retention settings -----------------------------------------------------------------------------
create table compliance_setting (
  tenant_id              uuid primary key references tenant(id) on delete cascade,
  audit_retention_days   integer not null default 2555 check (audit_retention_days between 365 and 36500),
  loto_retention_days    integer not null default 2555 check (loto_retention_days between 365 and 36500),
  updated_by             uuid references auth.users(id) on delete set null,
  updated_at             timestamptz not null default now()
);
create index compliance_setting_updated_by_idx on compliance_setting (updated_by);

alter table compliance_setting enable row level security;
create policy tenant_isolation on compliance_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- Deletes audit rows older than the tenant's retention (default 7 years). Service role only.
create or replace function audit_purge_expired(p_tenant uuid) returns integer
language plpgsql security definer set search_path = public as $$
declare
  days integer;
  n integer;
begin
  -- belt and braces next to the revoke below: blanket grants must not let members purge
  if current_setting('role', true) = 'authenticated' then
    raise exception 'audit_purge_expired is for the service role only' using errcode = '42501';
  end if;
  select coalesce((select audit_retention_days from compliance_setting where tenant_id = p_tenant), 2555)
    into days;
  perform set_config('app.audit_purge', 'on', true);
  delete from audit_log where tenant_id = p_tenant and at < now() - make_interval(days => days);
  get diagnostics n = row_count;
  perform set_config('app.audit_purge', 'off', true);
  return n;
end $$;
revoke all on function audit_purge_expired(uuid) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on function audit_purge_expired(uuid) from authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function audit_purge_expired(uuid) to service_role';
  end if;
end $$;

-- ---- LOTO -------------------------------------------------------------------------------------------
create table loto_template (
  id              uuid primary key,                                   -- UUIDv7 from the app
  tenant_id       uuid not null references tenant(id) on delete cascade,
  machine_id      uuid not null references machine(id) on delete cascade,
  energy_sources  jsonb not null check (jsonb_typeof(energy_sources) = 'array'
                                        and jsonb_array_length(energy_sources) between 1 and 50),
  note            text check (note is null or char_length(note) <= 2000),
  updated_by      uuid references auth.users(id) on delete set null,
  updated_at      timestamptz not null default now(),
  constraint loto_template_machine_uniq unique (tenant_id, machine_id)
);
create index loto_template_machine_idx on loto_template (machine_id);
create index loto_template_updated_by_idx on loto_template (updated_by);

alter table loto_template enable row level security;
create policy tenant_isolation on loto_template for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table loto_record (
  id                 uuid primary key,                                -- UUIDv7 from the app
  tenant_id          uuid not null references tenant(id) on delete cascade,
  machine_id         uuid not null references machine(id) on delete cascade,
  line_id            uuid references line(id) on delete set null,
  incident_id        uuid references incident(id) on delete set null,
  reason             text not null check (char_length(reason) between 1 and 500),
  energy_sources     jsonb not null check (jsonb_typeof(energy_sources) = 'array'
                                           and jsonb_array_length(energy_sources) between 1 and 50),
  locks              jsonb not null default '[]'::jsonb check (jsonb_typeof(locks) = 'array'),
  status             text not null default 'locked' check (status in ('locked', 'verified', 'released')),
  locked_by          uuid references auth.users(id) on delete set null,
  locked_at          timestamptz not null default now(),
  verified_by        uuid references auth.users(id) on delete set null,
  verified_at        timestamptz,
  verification_note  text check (verification_note is null or char_length(verification_note) <= 1000),
  released_by        uuid references auth.users(id) on delete set null,
  released_at        timestamptz,
  release_note       text check (release_note is null or char_length(release_note) <= 1000),
  created_at         timestamptz not null default now(),
  constraint loto_record_verified_has_time check (status <> 'verified' or verified_at is not null),
  constraint loto_record_released_has_time check (status <> 'released' or released_at is not null)
);
create index loto_record_machine_idx on loto_record (tenant_id, machine_id, id desc);
create index loto_record_line_idx on loto_record (tenant_id, line_id, id desc);
create index loto_record_incident_idx on loto_record (incident_id);
create index loto_record_locked_by_idx on loto_record (locked_by);
create index loto_record_verified_by_idx on loto_record (verified_by);
create index loto_record_released_by_idx on loto_record (released_by);

alter table loto_record enable row level security;
create policy tenant_read on loto_record for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy tenant_append on loto_record for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()));
create policy tenant_update on loto_record for update to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
-- no delete policy: members never delete a LOTO record (tenant deletion cascades as the owner)

create or replace function loto_record_guard() returns trigger
language plpgsql as $$
begin
  if old.status = 'released' then
    raise exception 'a released LOTO record cannot change' using errcode = 'P0001';
  end if;
  if new.machine_id <> old.machine_id or new.locked_at <> old.locked_at
     or new.locked_by is distinct from old.locked_by or new.energy_sources <> old.energy_sources
     or new.reason <> old.reason then
    raise exception 'LOTO lock details cannot change after locking' using errcode = 'P0001';
  end if;
  return new;
end $$;

create trigger loto_record_guard before update on loto_record
  for each row execute function loto_record_guard();

-- ---- row-change audit -------------------------------------------------------------------------------
create or replace function audit_row_change() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  r         jsonb := case when tg_op = 'DELETE' then to_jsonb(old) else to_jsonb(new) end;
  o         jsonb := case when tg_op = 'UPDATE' then to_jsonb(old) else null end;
  tid       uuid := (r->>'tenant_id')::uuid;
  verb      text;
  det       jsonb := jsonb_build_object('op', lower(tg_op));
  line      uuid;
  mach      uuid;
  k         text;
  changed   text[] := '{}';
  actor     uuid;
begin
  if tid is null or not exists (select 1 from tenant where id = tid) then
    return null;                                      -- tenant being deleted: nothing left to audit
  end if;
  verb := case tg_op when 'INSERT' then 'created' when 'UPDATE' then 'updated' else 'deleted' end;
  if tg_op = 'UPDATE' then
    for k in select jsonb_object_keys(r) loop
      if k not in ('updated_at', 'last_used_at', 'search_tsv', 'search_text') and r->k is distinct from o->k then
        changed := changed || k;
      end if;
    end loop;
    if cardinality(changed) = 0 then
      return null;
    end if;
    det := det || jsonb_build_object('changed', to_jsonb(changed));
    if r ? 'status' and r->'status' is distinct from o->'status' then
      verb := r->>'status';
      det := det || jsonb_build_object('from_status', o->>'status');
    elsif r ? 'revoked_at' and o->'revoked_at' = 'null'::jsonb and r->'revoked_at' <> 'null'::jsonb then
      verb := 'revoked';
    end if;
  end if;
  -- small, non-secret columns only (never text bodies, configs, hashes or tokens)
  foreach k in array array['status', 'kind', 'role', 'version', 'result', 'to_status', 'from_status',
                           'auto_open_incident', 'audit_retention_days', 'loto_retention_days', 'fault_code']
  loop
    if r ? k and r->k <> 'null'::jsonb and not (det ? k) then
      det := det || jsonb_build_object(k, r->k);
    end if;
  end loop;
  if tg_table_name = 'tenant_member' then
    det := det || jsonb_build_object('member', r->>'user_id');
  end if;
  mach := nullif(r->>'machine_id', '')::uuid;
  line := nullif(r->>'line_id', '')::uuid;
  if line is null and mach is not null then
    select m.line_id into line from machine m where m.id = mach;
  end if;
  if line is null and r ? 'incident_id' and r->>'incident_id' is not null then
    select i.line_id, coalesce(mach, i.machine_id) into line, mach from incident i where i.id = (r->>'incident_id')::uuid;
  end if;
  begin
    actor := auth.uid();                              -- null for service-role and migration writes
  exception when others then
    actor := null;
  end;
  insert into audit_log (tenant_id, user_id, action, detail, source, line_id, machine_id, target_table, target_id)
  values (tid, actor, tg_table_name || '.' || verb, det, 'db', line, mach, tg_table_name,
          coalesce(r->>'id', r->>'user_id', r->>'machine_id', r->>'tenant_id'));
  return null;
end $$;

-- The actor stays on the record after the user account is deleted (pseudonymous id), so no FK to auth.users.
alter table audit_log drop constraint if exists audit_log_user_id_fkey;

-- Attach to the key tables. Tables from other wave-20 migrations (sop, pfmea_item, ...) are attached when
-- present, so the order of 0029/0030 vs 0035 does not matter.
do $$
declare
  spec text[];
  specs text[][] := array[
    array['extraction',                  'update'],
    array['improvement_proposal_status', 'insert'],
    array['incident',                    'insert or update'],
    array['incident_event',              'insert'],
    array['incident_action',             'insert or update'],
    array['problem_report',              'insert or update or delete'],
    array['api_key',                     'insert or update or delete'],
    array['hmi_view_token',              'insert or update'],
    array['hmi_setting',                 'insert or update'],
    array['alarm_map',                   'update'],
    array['integration',                 'insert or update or delete'],
    array['tenant_member',               'insert or update or delete'],
    array['tenant_invite',               'insert or update'],
    array['compliance_setting',          'insert or update'],
    array['loto_template',               'insert or update'],
    array['loto_record',                 'insert or update'],
    array['sop',                         'insert or update'],
    array['sop_signoff',                 'insert'],
    array['pfmea_item',                  'insert or update'],
    array['pm_task',                     'insert or update']
  ];
begin
  foreach spec slice 1 in array specs loop
    if to_regclass('public.' || spec[1]) is not null then
      execute format('drop trigger if exists audit_row_change on %I', spec[1]);
      execute format('create trigger audit_row_change after %s on %I for each row execute function audit_row_change()',
                     spec[2], spec[1]);
    end if;
  end loop;
end $$;
