-- 0293 A year of tags, still fast (brief 293). EXPAND step only: nothing is renamed, altered or dropped.
--
--  * tag_reading: the new home of live readings, partitioned by day (native Postgres range partitioning on ts). Same
--    columns and primary key (parameter_id, ts) as process_sample, plus `late` (a sample that arrived through a backfill,
--    brief 283). The store reads and writes tag_reading from this release on. process_sample stays for the release still
--    running: a trigger mirrors what that release writes into tag_reading, and the existing rows are copied below.
--    Contract step (a later release, "-- contract: 0293_timeseries.sql"): drop the mirror trigger and process_sample.
--    Rows whose day has no partition yet land in tag_reading_default (a safety net; ts_create_day_partition moves them
--    into the day when it is created, and the worker creates days ahead).
--  * ts_minute (partitioned by month) and ts_hour: aggregates (count, sum, sum of squares, min, max) per parameter,
--    kept up to date by store.timeseries.refresh_rollups. Averages and standard deviations are computed from them.
--  * ts_settings: per-tenant retention (raw 30 days, minute data 13 months, hourly kept).
--    ts_rollup_state: how far each tenant's rollups are complete (reads fall back to raw past that point).
--  * ts_ensure_partitions / ts_apply_retention: security-definer functions, because a tenant session cannot run DDL.
--    Partitions are never granted to API roles and have RLS on without a policy: they are reached only through the
--    parent, so tenant RLS always applies.
-- Readings are copies of values read from plant systems; nothing here writes back to a plant.

-- ---- 1. tag_reading: flat -> partitioned by day --------------------------------------------------------------
create table tag_reading (
  tenant_id       uuid not null references tenant(id) on delete cascade,
  parameter_id    uuid not null,
  ts              timestamptz not null,
  value           double precision not null check (value not in ('NaN', 'Infinity', '-Infinity')),
  import_id       uuid references process_import(id) on delete set null,
  source_row      integer check (source_row >= 1),
  source          text check (source is null or source = any (array['file', 'opcua', 'mqtt'])),
  live_source_id  uuid references live_source(id) on delete set null,
  late            boolean not null default false,
  primary key (parameter_id, ts),
  foreign key (tenant_id, parameter_id) references process_parameter (tenant_id, id) on delete cascade
) partition by range (ts);
create index tag_reading_import_idx on tag_reading (import_id) where import_id is not null;
create index tag_reading_live_source_idx on tag_reading (live_source_id) where live_source_id is not null;
create index tag_reading_tenant_idx on tag_reading (tenant_id);
create index tag_reading_ts_brin on tag_reading using brin (ts);

alter table tag_reading enable row level security;
create policy tenant_isolation on tag_reading for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table tag_reading_default partition of tag_reading default;

-- ---- 2. rollups, settings, state ---------------------------------------------------------------------------------
create table ts_minute (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  parameter_id  uuid not null,
  bucket        timestamptz not null,                 -- start of the UTC minute
  n             integer not null check (n > 0),
  sum_v         double precision not null,
  sum_sq        double precision not null,
  min_v         double precision not null,
  max_v         double precision not null,
  primary key (parameter_id, bucket),
  foreign key (tenant_id, parameter_id) references process_parameter (tenant_id, id) on delete cascade
) partition by range (bucket);
create index ts_minute_tenant_idx on ts_minute (tenant_id, bucket);
alter table ts_minute enable row level security;
create policy tenant_isolation on ts_minute for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table ts_hour (
  tenant_id     uuid not null references tenant(id) on delete cascade,
  parameter_id  uuid not null,
  bucket        timestamptz not null,                 -- start of the UTC hour
  n             integer not null check (n > 0),
  sum_v         double precision not null,
  sum_sq        double precision not null,
  min_v         double precision not null,
  max_v         double precision not null,
  primary key (parameter_id, bucket),
  foreign key (tenant_id, parameter_id) references process_parameter (tenant_id, id) on delete cascade
);
create index ts_hour_tenant_idx on ts_hour (tenant_id, bucket);
alter table ts_hour enable row level security;
create policy tenant_isolation on ts_hour for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table ts_settings (
  tenant_id    uuid primary key references tenant(id) on delete cascade,
  raw_days     integer not null default 30 check (raw_days between 1 and 60),
  minute_days  integer not null default 395 check (minute_days between 30 and 800),
  hour_days    integer check (hour_days is null or hour_days between 395 and 3650),   -- null: kept
  updated_by   uuid references auth.users(id) on delete set null,
  updated_at   timestamptz not null default now()
);
create index ts_settings_by_idx on ts_settings (updated_by);
alter table ts_settings enable row level security;
create policy tenant_isolation on ts_settings for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table ts_rollup_state (
  tenant_id       uuid primary key references tenant(id) on delete cascade,
  rolled_through  timestamptz not null,               -- every minute before this is in ts_minute and ts_hour
  updated_at      timestamptz not null default now()
);
alter table ts_rollup_state enable row level security;
create policy tenant_isolation on ts_rollup_state for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- ---- 3. partition functions ----------------------------------------------------------------------------------
-- Internal: create one day partition of tag_reading (and any rows already sitting in the default partition for that
-- day are moved into it). Not granted to API roles.
create or replace function ts_lock_down(p_table regclass) returns void
language plpgsql set search_path = public, pg_temp as $$
declare r text;
begin
  execute format('alter table %s enable row level security', p_table);
  execute format('revoke all on table %s from public', p_table);
  for r in select rolname from pg_roles where rolname in ('anon', 'authenticated') loop
    execute format('revoke all on table %s from %I', p_table, r);
  end loop;
end $$;

create or replace function ts_create_day_partition(p_day date) returns boolean
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  nm text := 'tag_reading_p' || to_char(p_day, 'YYYYMMDD');
  lo timestamptz := (p_day::timestamp at time zone 'UTC');
  hi timestamptz := ((p_day + 1)::timestamp at time zone 'UTC');
begin
  if to_regclass('public.' || nm) is not null then
    return false;
  end if;
  begin
    execute format('create table %I partition of tag_reading for values from (%L) to (%L)', nm, lo, hi);
  exception when check_violation then
    -- the default partition already holds rows of this day: detach it, create the day, move the rows, re-attach
    alter table tag_reading detach partition tag_reading_default;
    execute format('create table %I partition of tag_reading for values from (%L) to (%L)', nm, lo, hi);
    insert into tag_reading (tenant_id, parameter_id, ts, value, import_id, source_row, source, live_source_id, late)
      select tenant_id, parameter_id, ts, value, import_id, source_row, source, live_source_id, late
      from tag_reading_default where ts >= lo and ts < hi
      on conflict (parameter_id, ts) do nothing;
    delete from tag_reading_default where ts >= lo and ts < hi;
    alter table tag_reading attach partition tag_reading_default default;
  end;
  perform ts_lock_down(('public.' || quote_ident(nm))::regclass);
  return true;
end $$;

-- Create the day partitions that cover [p_from, p_to], limited to 70 days back and 14 days ahead (a caller cannot make
-- thousands of tables). Returns how many were created.
create or replace function ts_ensure_partitions(p_from timestamptz, p_to timestamptz) returns integer
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  today date := (now() at time zone 'UTC')::date;
  d date := greatest((p_from at time zone 'UTC')::date, today - 70);
  last_d date := least((p_to at time zone 'UTC')::date, today + 14);
  made integer := 0;
begin
  while d <= last_d loop
    if ts_create_day_partition(d) then
      made := made + 1;
    end if;
    d := d + 1;
  end loop;
  return made;
end $$;

-- Month partitions of ts_minute covering [p_from, p_to] (30 months back, 2 months ahead).
create or replace function ts_ensure_minute_partitions(p_from timestamptz, p_to timestamptz) returns integer
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  this_month date := date_trunc('month', now() at time zone 'UTC')::date;
  m date := greatest(date_trunc('month', p_from at time zone 'UTC')::date, (this_month - interval '30 months')::date);
  last_m date := least(date_trunc('month', p_to at time zone 'UTC')::date, (this_month + interval '2 months')::date);
  nm text;
  made integer := 0;
begin
  while m <= last_m loop
    nm := 'ts_minute_p' || to_char(m, 'YYYYMM');
    if to_regclass('public.' || nm) is null then
      execute format('create table %I partition of ts_minute for values from (%L) to (%L)', nm,
                     (m::timestamp at time zone 'UTC'), ((m + interval '1 month')::timestamp at time zone 'UTC'));
      perform ts_lock_down(('public.' || quote_ident(nm))::regclass);
      made := made + 1;
    end if;
    m := (m + interval '1 month')::date;
  end loop;
  return made;
end $$;

-- ---- 4. retention ----------------------------------------------------------------------------------------------
-- Raw: whole day partitions older than the longest tenant setting are dropped, but only when every tenant's rollups are
-- complete past that day; a partition that holds imported history (import_id set) is emptied of live rows instead.
-- Shorter per-tenant settings are applied with a delete. Minute data: month partitions, same rule. Hourly: per-tenant
-- delete only when a tenant set hour_days. Returns what it did, as JSON.
create or replace function ts_apply_retention(p_now timestamptz default now()) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  raw_ceiling integer;
  min_ceiling integer;
  r record;
  t record;
  d date;
  p_end timestamptz;
  n bigint;
  has_imports boolean;
  dropped_raw integer := 0;
  dropped_minute integer := 0;
  kept_for_imports integer := 0;
  skipped integer := 0;
  deleted_raw bigint := 0;
  deleted_minute bigint := 0;
  deleted_hour bigint := 0;
begin
  select coalesce(max(coalesce(st.raw_days, 30)), 30), coalesce(max(coalesce(st.minute_days, 395)), 395)
    into raw_ceiling, min_ceiling
    from tenant te left join ts_settings st on st.tenant_id = te.id;

  for r in
    select c.relname from pg_inherits i join pg_class c on c.oid = i.inhrelid
    where i.inhparent = 'tag_reading'::regclass and c.relname ~ '^tag_reading_p[0-9]{8}$'
  loop
    d := to_date(substr(r.relname, 14), 'YYYYMMDD');
    p_end := ((d + 1)::timestamp at time zone 'UTC');
    continue when p_end > p_now - make_interval(days => raw_ceiling);
    if exists (select 1 from tenant te
               where exists (select 1 from process_parameter pp where pp.tenant_id = te.id)
                 and not exists (select 1 from ts_rollup_state s where s.tenant_id = te.id and s.rolled_through >= p_end)) then
      skipped := skipped + 1;     -- rollups not complete for someone: keep the raw rows
      continue;
    end if;
    execute format('select exists (select 1 from %I where import_id is not null)', r.relname) into has_imports;
    if has_imports then
      execute format('delete from %I where import_id is null', r.relname);
      kept_for_imports := kept_for_imports + 1;
    else
      execute format('drop table %I', r.relname);
      dropped_raw := dropped_raw + 1;
    end if;
  end loop;

  for t in select te.id as tenant_id, coalesce(st.raw_days, 30) as raw_days, coalesce(st.minute_days, 395) as minute_days,
                  st.hour_days, s.rolled_through
           from tenant te left join ts_settings st on st.tenant_id = te.id left join ts_rollup_state s on s.tenant_id = te.id
  loop
    if t.raw_days < raw_ceiling and t.rolled_through is not null then
      delete from tag_reading where tenant_id = t.tenant_id and import_id is null
        and ts < least(p_now - make_interval(days => t.raw_days), t.rolled_through);
      get diagnostics n = row_count;
      deleted_raw := deleted_raw + n;
    end if;
    if t.minute_days < min_ceiling then
      delete from ts_minute where tenant_id = t.tenant_id and bucket < p_now - make_interval(days => t.minute_days);
      get diagnostics n = row_count;
      deleted_minute := deleted_minute + n;
    end if;
    if t.hour_days is not null then
      delete from ts_hour where tenant_id = t.tenant_id and bucket < p_now - make_interval(days => t.hour_days);
      get diagnostics n = row_count;
      deleted_hour := deleted_hour + n;
    end if;
  end loop;

  for r in
    select c.relname from pg_inherits i join pg_class c on c.oid = i.inhrelid
    where i.inhparent = 'ts_minute'::regclass and c.relname ~ '^ts_minute_p[0-9]{6}$'
  loop
    p_end := ((to_date(substr(r.relname, 12), 'YYYYMM') + interval '1 month')::timestamp at time zone 'UTC');
    if p_end <= p_now - make_interval(days => min_ceiling) then
      execute format('drop table %I', r.relname);
      dropped_minute := dropped_minute + 1;
    end if;
  end loop;

  return jsonb_build_object('dropped_raw_partitions', dropped_raw, 'dropped_minute_partitions', dropped_minute,
    'emptied_import_partitions', kept_for_imports, 'skipped_partitions', skipped, 'deleted_raw_rows', deleted_raw,
    'deleted_minute_rows', deleted_minute, 'deleted_hour_rows', deleted_hour);
end $$;

revoke execute on function ts_create_day_partition(date) from public;
revoke execute on function ts_lock_down(regclass) from public;
revoke execute on function ts_ensure_partitions(timestamptz, timestamptz) from public;
revoke execute on function ts_ensure_minute_partitions(timestamptz, timestamptz) from public;
revoke execute on function ts_apply_retention(timestamptz) from public;
grant execute on function ts_ensure_partitions(timestamptz, timestamptz) to authenticated, service_role;
grant execute on function ts_ensure_minute_partitions(timestamptz, timestamptz) to authenticated, service_role;
grant execute on function ts_apply_retention(timestamptz) to service_role;

-- ---- 5. mirror the running release, copy what exists --------------------------------------------------------------
create or replace function ts_mirror_sample() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  insert into tag_reading (tenant_id, parameter_id, ts, value, import_id, source_row, source, live_source_id)
  values (new.tenant_id, new.parameter_id, new.ts, new.value, new.import_id, new.source_row, new.source, new.live_source_id)
  on conflict (parameter_id, ts) do nothing;
  return null;
end $$;
create trigger process_sample_mirror after insert on process_sample for each row execute function ts_mirror_sample();

do $$
declare d record;
begin
  perform ts_lock_down('tag_reading_default'::regclass);
  for d in select distinct (ts at time zone 'UTC')::date as day from process_sample loop
    perform ts_create_day_partition(d.day);
  end loop;
end $$;

insert into tag_reading (tenant_id, parameter_id, ts, value, import_id, source_row, source, live_source_id)
  select tenant_id, parameter_id, ts, value, import_id, source_row, source, live_source_id from process_sample
  on conflict (parameter_id, ts) do nothing;
