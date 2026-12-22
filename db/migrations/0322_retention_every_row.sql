-- 0322 Old readings really go (brief 322). EXPAND step only: new functions; no table, column or row changes here.
--
-- ts_apply_retention (0293) removed raw rows by dropping whole day partitions, and row by row only for companies with a
-- shorter setting than the longest one. So a late reading in tag_reading_default (no partition for its day) was kept for
-- good by every company on the longest setting. The release that ships with this migration calls instead:
--   ts_drop_expired_partition  one expired day partition per call, after building its roll-ups
--   ts_expired_parameters      every tag that still has a raw reading older than its company's setting, in any partition
--   ts_expire_raw              one batch of one tag: build the roll-ups, then delete (one short transaction per call)
--   ts_trim_rollups            minute and hour retention, for every company
--   ts_retention_health        what /admin/health shows
-- ts_apply_retention stays for the release still running; a later contract step drops it.
-- Readings with import_id set (history files someone imported) are not removed by any of this, as before.
-- All of these are for the service role (the worker and the admin health page). Read-only toward plant systems.

-- Build the roll-ups for one tag's raw readings between two moments, before those rows are removed. A bucket is only
-- replaced by one built from MORE readings: rows already removed, and a second copy of them arriving late, can then
-- never shrink or double a figure.
create or replace function ts_keep_rollups(p_tenant uuid, p_parameter uuid, p_lo timestamptz, p_hi timestamptz,
                                           p_now timestamptz) returns void
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  lo timestamptz := date_trunc('hour', p_lo, 'UTC');
  hi timestamptz := date_trunc('hour', p_hi, 'UTC') + interval '1 hour';
  minute_from timestamptz;
  hour_from timestamptz;
begin
  select p_now - make_interval(days => coalesce(max(minute_days), 395)),
         coalesce(p_now - make_interval(days => max(hour_days)), '-infinity')
    into minute_from, hour_from from ts_settings where tenant_id = p_tenant;

  if hi > minute_from then
    perform ts_ensure_minute_partitions(greatest(lo, minute_from), hi);
    insert into ts_minute as m (tenant_id, parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v)
    select p_tenant, p_parameter, date_trunc('minute', ts, 'UTC'), count(*), sum(value), sum(value * value),
           min(value), max(value)
    from tag_reading where parameter_id = p_parameter and ts >= lo and ts < hi
    group by date_trunc('minute', ts, 'UTC')
    having date_trunc('minute', ts, 'UTC') >= minute_from
    on conflict (parameter_id, bucket) do update set n = excluded.n, sum_v = excluded.sum_v, sum_sq = excluded.sum_sq,
      min_v = excluded.min_v, max_v = excluded.max_v where excluded.n > m.n;
  end if;

  -- hours from the raw rows (the minute may be past its own retention), then from minutes (they may know more)
  insert into ts_hour as h (tenant_id, parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v)
  select p_tenant, p_parameter, date_trunc('hour', ts, 'UTC'), count(*), sum(value), sum(value * value),
         min(value), max(value)
  from tag_reading where parameter_id = p_parameter and ts >= lo and ts < hi
  group by date_trunc('hour', ts, 'UTC')
  having date_trunc('hour', ts, 'UTC') >= hour_from
  on conflict (parameter_id, bucket) do update set n = excluded.n, sum_v = excluded.sum_v, sum_sq = excluded.sum_sq,
    min_v = excluded.min_v, max_v = excluded.max_v where excluded.n > h.n;

  insert into ts_hour as h (tenant_id, parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v)
  select p_tenant, p_parameter, date_trunc('hour', bucket, 'UTC'), sum(n), sum(sum_v), sum(sum_sq), min(min_v),
         max(max_v)
  from ts_minute where parameter_id = p_parameter and bucket >= lo and bucket < hi
  group by date_trunc('hour', bucket, 'UTC')
  having date_trunc('hour', bucket, 'UTC') >= hour_from
  on conflict (parameter_id, bucket) do update set n = excluded.n, sum_v = excluded.sum_v, sum_sq = excluded.sum_sq,
    min_v = excluded.min_v, max_v = excluded.max_v where excluded.n > h.n;
end $$;

create or replace function ts_expired_parameters(p_now timestamptz) returns setof uuid
language sql stable security definer set search_path = public, pg_temp as $$
  select r.parameter_id from tag_reading r left join ts_settings st on st.tenant_id = r.tenant_id
  where r.import_id is null and r.ts < p_now - interval '1 day'      -- the shortest setting; lets partitions be pruned
    and r.ts < p_now - make_interval(days => coalesce(st.raw_days, 30))
  union
  select r.parameter_id from process_sample r left join ts_settings st on st.tenant_id = r.tenant_id
  where r.import_id is null and r.ts < p_now - make_interval(days => coalesce(st.raw_days, 30))
$$;

-- One batch: the oldest p_batch expired readings of one tag, in tag_reading (whichever partition, the default one
-- included) and in the old process_sample table. Returns how many rows went; 0 means this tag is done.
create or replace function ts_expire_raw(p_parameter uuid, p_now timestamptz, p_batch integer) returns integer
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  t_id uuid;
  cut timestamptz;
  stamps timestamptz[];
  gone integer := 0;
  old_gone integer;
begin
  select pp.tenant_id, p_now - make_interval(days => coalesce(st.raw_days, 30)) into t_id, cut
    from process_parameter pp left join ts_settings st on st.tenant_id = pp.tenant_id where pp.id = p_parameter;
  if t_id is null then
    return 0;
  end if;

  select array_agg(x.ts order by x.ts) into stamps from (
    select ts from tag_reading where parameter_id = p_parameter and ts < cut and import_id is null
    order by ts limit greatest(p_batch, 1)) x;
  if stamps is not null then
    perform ts_keep_rollups(t_id, p_parameter, stamps[1], stamps[array_upper(stamps, 1)], p_now);
    -- only the rows just counted: one that arrives between the two statements waits for the next batch
    delete from tag_reading where parameter_id = p_parameter and ts = any (stamps) and ts < cut and import_id is null;
    get diagnostics gone = row_count;
  end if;

  delete from process_sample where parameter_id = p_parameter and import_id is null and ts in (
    select ts from process_sample where parameter_id = p_parameter and ts < cut and import_id is null
    order by ts limit greatest(p_batch, 1));
  get diagnostics old_gone = row_count;
  return gone + old_gone;
end $$;

-- Drop ONE day partition that is wholly older than the longest raw setting, after building its roll-ups. Returns its
-- name, or null when there is none left. One per call, so the lock on tag_reading is held for one drop only.
-- A partition holding imported history is left to ts_expire_raw.
create or replace function ts_drop_expired_partition(p_now timestamptz) returns text
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  ceiling_days integer;
  r record;
  g record;
  has_imports boolean;
begin
  select coalesce(max(coalesce(st.raw_days, 30)), 30) into ceiling_days
    from tenant te left join ts_settings st on st.tenant_id = te.id;
  for r in
    select c.relname from pg_inherits i join pg_class c on c.oid = i.inhrelid
    where i.inhparent = 'tag_reading'::regclass and c.relname ~ '^tag_reading_p[0-9]{8}$'
    order by c.relname
  loop
    continue when ((to_date(substr(r.relname, 14), 'YYYYMMDD') + 1)::timestamp at time zone 'UTC')
                  > p_now - make_interval(days => ceiling_days);
    execute format('select exists (select 1 from %I where import_id is not null)', r.relname) into has_imports;
    continue when has_imports;
    execute format('lock table %I in share mode', r.relname);     -- no new rows between the roll-up and the drop
    for g in execute format('select tenant_id, parameter_id, min(ts) as lo, max(ts) as hi from %I group by 1, 2',
                            r.relname) loop
      perform ts_keep_rollups(g.tenant_id, g.parameter_id, g.lo, g.hi, p_now);
    end loop;
    execute format('drop table %I', r.relname);
    return r.relname;
  end loop;
  return null;
end $$;

-- Minute and hour retention. Every company is trimmed, the one on the longest setting too.
create or replace function ts_trim_rollups(p_now timestamptz) returns jsonb
language plpgsql security definer set search_path = public, pg_temp as $$
declare
  ceiling_days integer;
  r record;
  t record;
  n bigint;
  dropped integer := 0;
  deleted_minute bigint := 0;
  deleted_hour bigint := 0;
begin
  select coalesce(max(coalesce(st.minute_days, 395)), 395) into ceiling_days
    from tenant te left join ts_settings st on st.tenant_id = te.id;
  for r in
    select c.relname from pg_inherits i join pg_class c on c.oid = i.inhrelid
    where i.inhparent = 'ts_minute'::regclass and c.relname ~ '^ts_minute_p[0-9]{6}$'
  loop
    if ((to_date(substr(r.relname, 12), 'YYYYMM') + interval '1 month')::timestamp at time zone 'UTC')
       <= p_now - make_interval(days => ceiling_days) then
      execute format('drop table %I', r.relname);
      dropped := dropped + 1;
    end if;
  end loop;
  for t in select te.id as tenant_id, coalesce(st.minute_days, 395) as minute_days, st.hour_days
           from tenant te left join ts_settings st on st.tenant_id = te.id
  loop
    delete from ts_minute where tenant_id = t.tenant_id and bucket < p_now - make_interval(days => t.minute_days);
    get diagnostics n = row_count;
    deleted_minute := deleted_minute + n;
    if t.hour_days is not null then
      delete from ts_hour where tenant_id = t.tenant_id and bucket < p_now - make_interval(days => t.hour_days);
      get diagnostics n = row_count;
      deleted_hour := deleted_hour + n;
    end if;
  end loop;
  return jsonb_build_object('dropped_minute_partitions', dropped, 'deleted_minute_rows', deleted_minute,
                            'deleted_hour_rows', deleted_hour);
end $$;

-- Per company: its raw setting, the oldest raw reading still held (imported history aside) and how many rows sit in
-- the default partition.
create or replace function ts_retention_health()
returns table (tenant_id uuid, raw_days integer, oldest timestamptz, default_rows bigint)
language sql stable security definer set search_path = public, pg_temp as $$
  with old as (
    select pp.tenant_id, min(least(a.ts, b.ts)) as oldest
    from process_parameter pp
    left join lateral (select ts from tag_reading r where r.parameter_id = pp.id and r.import_id is null
                       order by ts limit 1) a on true
    left join lateral (select ts from process_sample r where r.parameter_id = pp.id and r.import_id is null
                       order by ts limit 1) b on true
    group by pp.tenant_id),
  stray as (select d.tenant_id, count(*) as n from tag_reading_default d group by d.tenant_id)
  select te.id, coalesce(st.raw_days, 30), old.oldest, coalesce(stray.n, 0)
  from tenant te
  left join ts_settings st on st.tenant_id = te.id
  left join old on old.tenant_id = te.id
  left join stray on stray.tenant_id = te.id
$$;

-- Service role only. Hosted Postgres grants new functions to the API roles by default, so revoke those too; the same
-- for the 0293 functions that remove or move rows.
do $$
declare f text; r text;
begin
  foreach f in array array[
    'ts_keep_rollups(uuid, uuid, timestamptz, timestamptz, timestamptz)', 'ts_expired_parameters(timestamptz)',
    'ts_expire_raw(uuid, timestamptz, integer)', 'ts_drop_expired_partition(timestamptz)',
    'ts_trim_rollups(timestamptz)', 'ts_retention_health()', 'ts_apply_retention(timestamptz)',
    'ts_create_day_partition(date)']
  loop
    execute format('revoke all on function %s from public', f);
    for r in select rolname from pg_roles where rolname in ('anon', 'authenticated') loop
      execute format('revoke all on function %s from %I', f, r);
    end loop;
  end loop;
  foreach f in array array[
    'ts_expired_parameters(timestamptz)', 'ts_expire_raw(uuid, timestamptz, integer)',
    'ts_drop_expired_partition(timestamptz)', 'ts_trim_rollups(timestamptz)', 'ts_retention_health()']
  loop
    execute format('grant execute on function %s to service_role', f);
  end loop;
end $$;
