-- 0373 One source at a time (brief 373). Additive only.
--
-- A line can have two records of the same days: what a live connection read and the plant's own export. THE RULE, in
-- this file and nowhere else: for a line and a stretch of time one source counts. Live where it was read; the export
-- where it was not. Never both, never an average. A person may choose the export for a stretch (line_source_choice).
-- Repairs from the maintenance system are another kind of record and are not touched (rules.downtime chooses those).
--
--  * line_export_time(line): the time in which the export counts on a line, for counts and for stops apart. It is where
--    the export has something, less where live was read (chosen stretches are not taken off).
--      "Has something": for counts, the periods of its production rows. For stops, where there is a stop log, what its
--    stops and counts cover, quiet time of up to 24 hours included: a kept log with no stop says there was none.
--      "Read" is, per connection that reads run state or counts: its recorded reading stretches (0368), and before its
--      first one the periods and stops it wrote, less its gaps (0336). Time before the connection was set up is not
--      "read": history fetched afterwards does not displace an export, so a before number stays when a connection starts.
--      Collector event sources without a connection (0024) count as read while their stops last.
--  * production_counted / downtime_counted: the two tables as the numbers read them. A line with one source is
--    returned exactly as stored. On a line with both, a row is cut to the time in which its source counts and its
--    counts are shared by time. Every number reads these; only writers and the export-against-itself check read the
--    tables.

create table line_source_choice (
  id          uuid primary key,                                   -- UUIDv7 from the app
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  from_ts     timestamptz not null,
  to_ts       timestamptz not null,
  reason      text not null check (char_length(reason) between 1 and 500),
  chosen_by   text not null check (char_length(chosen_by) between 1 and 120),
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  undone_at   timestamptz,
  undone_by   text check (char_length(undone_by) between 1 and 120),
  constraint line_source_choice_order check (to_ts > from_ts)
);
create index line_source_choice_line_idx on line_source_choice (line_id, from_ts);
create index line_source_choice_tenant_idx on line_source_choice (tenant_id);
create index line_source_choice_created_by_idx on line_source_choice (created_by);

alter table line_source_choice enable row level security;
create policy tenant_isolation on line_source_choice for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  -- FK checks bypass RLS: the line must be the same company's
  with check (tenant_id in (select my_tenant_ids())
              and exists (select 1 from line l where l.id = line_id and l.tenant_id = line_source_choice.tenant_id));

create index downtime_event_live_idx on downtime_event (line_id, started_at) where source <> 'file';

-- What each line's export covers, kept so that no reader goes through years of rows to know it. Written only by the
-- triggers below, and only when an export's rows change: live rows and corrected counts cost nothing.
create table line_export_cover (
  line_id    uuid primary key references line(id) on delete cascade,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  runs       tstzmultirange not null default '{}',   -- the periods of its production rows
  -- the same periods, and those of its stop log, each made 24 hours longer: records with at most 24 quiet hours
  -- between them grow into one span
  runs_pad   tstzmultirange not null default '{}',
  stops_pad  tstzmultirange not null default '{}'
);
create index line_export_cover_tenant_idx on line_export_cover (tenant_id);
alter table line_export_cover enable row level security;
create policy tenant_read on line_export_cover for select to authenticated using (tenant_id in (select my_tenant_ids()));

-- a line with live rows of production, found without going through its export
-- the few rows longer than 24 hours, for the views below
create index production_run_long_idx on production_run (line_id, started_at) where ended_at - started_at > interval '24 hours';
create index downtime_event_long_idx on downtime_event (line_id, started_at) where ended_at - started_at > interval '24 hours';
create index production_run_live_idx on production_run (line_id) where connection_id is not null;

-- One writer of an export at a time per company: two at once would each miss the other's rows.
create function export_cover_lock(p_tenant uuid) returns void language sql set search_path = public as $$
  select pg_advisory_xact_lock(hashtextextended('export_cover:' || p_tenant, 0))
$$;

-- security definer: whoever imports may not write the cover directly.
create function production_run_export_cover() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  lines uuid[];
  t uuid;
begin
  if tg_op = 'INSERT' then
    for t in select distinct tenant_id from new_rows where line_id is not null and connection_id is null order by 1 loop
      perform export_cover_lock(t);
    end loop;
    if t is null then return null; end if;
    insert into line_export_cover as c (line_id, tenant_id, runs, runs_pad)
    select n.line_id, n.tenant_id, range_agg(tstzrange(n.started_at, n.ended_at)), range_agg(tstzrange(n.started_at, n.ended_at + interval '24 hours', '[]'))
    from new_rows n where n.line_id is not null and n.connection_id is null group by 1, 2
    on conflict (line_id) do update set runs = c.runs + excluded.runs, runs_pad = c.runs_pad + excluded.runs_pad
      where not (c.runs @> excluded.runs and c.runs_pad @> excluded.runs_pad);
    return null;
  end if;
  if tg_op = 'UPDATE' then
    -- a row whose time and line stayed changes nothing
    with was as (select id, tenant_id, line_id, started_at, ended_at from old_rows where connection_id is null),
         now_ as (select id, tenant_id, line_id, started_at, ended_at from new_rows where connection_id is null),
         moved as ((table was except table now_) union all (table now_ except table was))
    select array_agg(distinct line_id), min(tenant_id::text)::uuid into lines, t from moved where line_id is not null;
  else
    select array_agg(distinct line_id), min(tenant_id::text)::uuid into lines, t from old_rows
    where line_id is not null and connection_id is null;
  end if;
  if lines is null then return null; end if;
  perform export_cover_lock(t);
  if tg_op = 'UPDATE' then
    insert into line_export_cover (line_id, tenant_id) select l.id, l.tenant_id from line l where l.id = any(lines)
    on conflict do nothing;
  end if;
  -- on a delete the line itself may be going: only a cover that is still there is worked out again
  update line_export_cover c set runs = coalesce(q.a, '{}'), runs_pad = coalesce(q.b, '{}')
    from unnest(lines) l(id) cross join lateral (
      select range_agg(tstzrange(n.started_at, n.ended_at)) as a, range_agg(tstzrange(n.started_at, n.ended_at + interval '24 hours', '[]')) as b
      from production_run n where n.line_id = l.id and n.connection_id is null) q
  where c.line_id = l.id;
  return null;
end $$;
create trigger production_run_export_cover_ins after insert on production_run referencing new table as new_rows
  for each statement execute function production_run_export_cover();
create trigger production_run_export_cover_upd after update on production_run referencing old table as old_rows new table as new_rows
  for each statement execute function production_run_export_cover();
create trigger production_run_export_cover_del after delete on production_run referencing old table as old_rows
  for each statement execute function production_run_export_cover();

create function downtime_event_export_cover() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  lines uuid[];
  t uuid;
begin
  if tg_op = 'INSERT' then
    for t in select distinct tenant_id from new_rows where line_id is not null and source = 'file' order by 1 loop
      perform export_cover_lock(t);
    end loop;
    if t is null then return null; end if;
    insert into line_export_cover as c (line_id, tenant_id, stops_pad)
    select n.line_id, n.tenant_id, range_agg(tstzrange(n.started_at, n.ended_at + interval '24 hours', '[]'))
    from new_rows n where n.line_id is not null and n.source = 'file' group by 1, 2
    on conflict (line_id) do update set stops_pad = c.stops_pad + excluded.stops_pad
      where not (c.stops_pad @> excluded.stops_pad);
    return null;
  end if;
  if tg_op = 'UPDATE' then
    -- a row whose time and line stayed changes nothing
    with was as (select id, tenant_id, line_id, started_at, ended_at from old_rows where source = 'file'),
         now_ as (select id, tenant_id, line_id, started_at, ended_at from new_rows where source = 'file'),
         moved as ((table was except table now_) union all (table now_ except table was))
    select array_agg(distinct line_id), min(tenant_id::text)::uuid into lines, t from moved where line_id is not null;
  else
    select array_agg(distinct line_id), min(tenant_id::text)::uuid into lines, t from old_rows
    where line_id is not null and source = 'file';
  end if;
  if lines is null then return null; end if;
  perform export_cover_lock(t);
  if tg_op = 'UPDATE' then
    insert into line_export_cover (line_id, tenant_id) select l.id, l.tenant_id from line l where l.id = any(lines)
    on conflict do nothing;
  end if;
  -- on a delete the line itself may be going: only a cover that is still there is worked out again
  update line_export_cover c set stops_pad = coalesce(q.b, '{}')
    from unnest(lines) l(id) cross join lateral (
      select range_agg(tstzrange(n.started_at, n.ended_at + interval '24 hours', '[]')) as b from downtime_event n where n.line_id = l.id and n.source = 'file') q
  where c.line_id = l.id;
  return null;
end $$;
create trigger downtime_event_export_cover_ins after insert on downtime_event referencing new table as new_rows
  for each statement execute function downtime_event_export_cover();
create trigger downtime_event_export_cover_upd after update on downtime_event referencing old table as old_rows new table as new_rows
  for each statement execute function downtime_event_export_cover();
create trigger downtime_event_export_cover_del after delete on downtime_event referencing old table as old_rows
  for each statement execute function downtime_event_export_cover();

insert into line_export_cover (line_id, tenant_id, runs, runs_pad)
select line_id, tenant_id, range_agg(tstzrange(started_at, ended_at)),
       range_agg(tstzrange(started_at, ended_at + interval '24 hours', '[]'))
from production_run where line_id is not null and connection_id is null group by 1, 2;
insert into line_export_cover (line_id, tenant_id, stops_pad)
select line_id, tenant_id, range_agg(tstzrange(started_at, ended_at + interval '24 hours', '[]'))
from downtime_event where line_id is not null and source = 'file' group by 1, 2
on conflict (line_id) do update set stops_pad = excluded.stops_pad;

create function line_export_time(p_line uuid, out runs tstzmultirange, out stops tstzmultirange)
language plpgsql stable set search_path = public as $$
declare
  lo timestamptz;         -- the export's first and last moment
  hi timestamptz;
  live tstzmultirange;    -- where live was read
  chosen tstzmultirange;  -- where a person chose the export
begin
  -- for stops, what its stop log and its counts cover, quiet time of up to 24 hours included; only where there is a
  -- stop log at all: a line whose export is counts alone keeps its live stops
  select c.runs, case when isempty(c.stops_pad) then '{}' else (
           select coalesce(range_agg(tstzrange(lower(u), upper(u) - interval '24 hours')), '{}')
           from unnest(c.runs_pad + c.stops_pad) u) end
  into runs, stops from line_export_cover c where c.line_id = p_line;
  if not found then
    return;
  end if;
  if isempty(runs) and isempty(stops) then
    return;
  end if;
  lo := lower(runs + stops);
  hi := upper(runs + stops);

  select coalesce(range_agg(z.m), '{}') into live from (
    -- what each connection read, less what it could not
    select (coalesce(rd.m, '{}') - coalesce(gp.m, '{}')) * tstzmultirange(tstzrange(c.created_at, null)) as m
    from connection c
    left join lateral (select min(started_at) as at from connection_reading where connection_id = c.id) f on true
    cross join lateral (
      select range_agg(q.r) as m from (
        select tstzrange(started_at, until_at) r from connection_reading
          where connection_id = c.id and until_at > lo and started_at < hi
        union all
        select tstzrange(p.started_at, least(p.ended_at, f.at)) from production_run p
          where p.connection_id = c.id and p.started_at < least(f.at, hi) and p.ended_at > lo
        union all
        select tstzrange(d.started_at, least(d.ended_at, f.at)) from downtime_event d
          where d.connection_id = c.id and d.started_at < least(f.at, hi) and d.ended_at > lo) q) rd
    cross join lateral (
      select range_agg(tstzrange(started_at, ended_at)) as m from connection_gap
      where connection_id = c.id and ended_at > lo and started_at < hi) gp
    where c.line_id = p_line
      -- one that only reads temperatures says nothing about stops and counts
      and (exists (select 1 from signal_map s where s.connection_id = c.id
                   and s.role in ('run_state', 'good_count', 'reject_count'))
           or exists (select 1 from production_run p where p.connection_id = c.id)
           or exists (select 1 from downtime_event d where d.connection_id = c.id))
    union all
    select range_agg(tstzrange(started_at, ended_at)) from downtime_event
    where line_id = p_line and source <> 'file' and connection_id is null) z;

  select coalesce(range_agg(tstzrange(from_ts, to_ts)), '{}') into chosen
  from line_source_choice where line_id = p_line and undone_at is null;

  runs := runs - (live - chosen);
  stops := stops - (live - chosen);
end $$;

-- The lines that hold both sources, with the time in which the export counts (empty when live was read throughout: the
-- export's rows then count nowhere).
create function export_time_by_line() returns table (line_id uuid, runs tstzmultirange, stops tstzmultirange)
language plpgsql stable rows 5 set search_path = public as $$
begin
  -- nothing live in sight: the usual answer, at no cost
  if not exists (select 1 from connection) and not exists (select 1 from live_source) then
    return;
  end if;
  return query
    select l.id, e.runs, e.stops
    from (select x.id from line x
          where exists (select 1 from line_export_cover e where e.line_id = x.id)
            -- something live was stored for it: a connection that never read anything displaces nothing
            and (exists (select 1 from downtime_event d where d.line_id = x.id and d.source <> 'file')
                 or exists (select 1 from production_run r where r.line_id = x.id and r.connection_id is not null)
                 or exists (select 1 from connection c join connection_reading g on g.connection_id = c.id
                            where c.line_id = x.id))
          offset 0) l                                  -- the time is worked out only for lines that have both
    cross join lateral line_export_time(l.id) e;
end $$;

-- The rows of a line that lie across a change of source. Functions, so that the planner sees what they really cost: read
-- in place, their estimate alone made Postgres compile every query first, hundreds of milliseconds for nothing.
create function production_run_across(p_line uuid, p_time tstzmultirange) returns setof uuid
language sql stable rows 20 cost 1000 set search_path = public set jit = off as $$
  select distinct x.id
  from unnest(p_time) u
  cross join lateral (values (lower(u)), (upper(u))) v(at)
  cross join lateral (
      select id from production_run r where r.line_id = p_line and r.started_at < v.at
        and r.started_at > v.at - interval '24 hours' and r.ended_at > v.at
      union all
      select id from production_run r where r.line_id = p_line and r.started_at <= v.at - interval '24 hours'
        and r.ended_at > v.at and r.ended_at - r.started_at > interval '24 hours') x
$$;
create function downtime_event_across(p_line uuid, p_time tstzmultirange) returns setof uuid
language sql stable rows 20 cost 1000 set search_path = public set jit = off as $$
  select distinct x.id
  from unnest(p_time) u
  cross join lateral (values (lower(u)), (upper(u))) v(at)
  cross join lateral (
      select id from downtime_event d where d.line_id = p_line and d.started_at < v.at
        and d.started_at > v.at - interval '24 hours' and d.ended_at > v.at
      union all
      select id from downtime_event d where d.line_id = p_line and d.started_at <= v.at - interval '24 hours'
        and d.ended_at > v.at and d.ended_at - d.started_at > interval '24 hours') x
$$;

-- security_invoker: the caller's row-level security applies, as on the tables.
-- Each view is the rows taken whole (from the table, so its indexes serve them) and, on a line with both sources, the
-- few that lie across a change of source, cut. Those are found from the changes, not by looking at every row: at each
-- change the rows of the 24 hours before it, and the few longer ones from an index of their own.
create view production_counted with (security_invoker = true) as
  with m_all as materialized (select line_id, runs as t from export_time_by_line()),
  across as materialized (
    select x.id from m_all m cross join lateral production_run_across(m.line_id, m.t) x(id))
  select r.id, r.tenant_id, r.import_id, r.line_id, r.machine_id, r.line_ref, r.machine_ref, r.natural_key, r.shift,
         r.started_at, r.ended_at, r.good_count, r.scrap_count, r.ideal_cycle_seconds, r.source_row, r.match_method,
         r.match_reason, r.created_at, r.connection_id, r.trace, r.plant_availability, r.plant_performance,
         r.plant_quality, r.plant_oee, r.ideal_cycle_basis
  from production_run r
  -- whole: no export time on the line, an export row inside it, or a live row clear of it
  where not exists (select 1 from m_all m where m.line_id = r.line_id
                    and case when r.connection_id is null then not m.t @> tstzrange(r.started_at, r.ended_at)
                             else m.t && tstzrange(r.started_at, r.ended_at) end)
  union all
  select r.id, r.tenant_id, r.import_id, r.line_id, r.machine_id, r.line_ref, r.machine_ref, r.natural_key, r.shift,
         lower(p.u), upper(p.u),
         (round(r.good_count * extract(epoch from upper(p.u) - r.started_at) / extract(epoch from r.ended_at - r.started_at))
          - round(r.good_count * extract(epoch from lower(p.u) - r.started_at) / extract(epoch from r.ended_at - r.started_at)))::int,
         (round(r.scrap_count * extract(epoch from upper(p.u) - r.started_at) / extract(epoch from r.ended_at - r.started_at))
          - round(r.scrap_count * extract(epoch from lower(p.u) - r.started_at) / extract(epoch from r.ended_at - r.started_at)))::int,
         r.ideal_cycle_seconds, r.source_row, r.match_method, r.match_reason, r.created_at, r.connection_id, r.trace,
         r.plant_availability, r.plant_performance, r.plant_quality, r.plant_oee, r.ideal_cycle_basis
  from across a
  join production_run r on r.id = a.id
  join m_all m on m.line_id = r.line_id
  cross join lateral unnest(
    case when r.connection_id is null then tstzmultirange(tstzrange(r.started_at, r.ended_at)) * m.t
         else tstzmultirange(tstzrange(r.started_at, r.ended_at)) - m.t end) as p(u)
  where case when r.connection_id is null then not m.t @> tstzrange(r.started_at, r.ended_at)
             else m.t && tstzrange(r.started_at, r.ended_at) end;

-- A stop with no length counts or not as its moment does. An open stop stays open only while the export does not take
-- over after what is stored.
create view downtime_counted with (security_invoker = true) as
  with m_all as materialized (select line_id, stops as t from export_time_by_line()),
  across as materialized (
    select x.id from m_all m cross join lateral downtime_event_across(m.line_id, m.t) x(id)
    union
    select d.id from m_all m join downtime_event d on d.line_id = m.line_id
    where d.is_open and m.t && tstzrange(d.ended_at, null))
  select d.id, d.tenant_id, d.import_id, d.line_id, d.machine_id, d.line_ref, d.machine_ref, d.natural_key,
         d.started_at, d.ended_at, d.reason_code, d.reason_text, d.planned, d.source_row, d.match_method,
         d.match_reason, d.created_at, d.source, d.live_source_id, d.live_state, d.is_open, d.connection_id, d.trace,
         d.oee_loss
  from downtime_event d
  where not exists (select 1 from m_all m where m.line_id = d.line_id
                    and case when d.ended_at = d.started_at then (m.t @> d.started_at) <> (d.source = 'file')
                             when d.source = 'file' then not m.t @> tstzrange(d.started_at, d.ended_at)
                             else m.t && tstzrange(d.started_at, d.ended_at)
                                  or (d.is_open and m.t && tstzrange(d.ended_at, null)) end)
  union all
  select d.id, d.tenant_id, d.import_id, d.line_id, d.machine_id, d.line_ref, d.machine_ref, d.natural_key,
         lower(p.u), upper(p.u), d.reason_code, d.reason_text, d.planned, d.source_row, d.match_method,
         d.match_reason, d.created_at, d.source, d.live_source_id, d.live_state,
         d.is_open and upper(p.u) = d.ended_at and not (m.t && tstzrange(d.ended_at, null)), d.connection_id, d.trace,
         d.oee_loss
  from across a
  join downtime_event d on d.id = a.id
  join m_all m on m.line_id = d.line_id
  cross join lateral unnest(
    case when d.source = 'file' then tstzmultirange(tstzrange(d.started_at, d.ended_at)) * m.t
         else tstzmultirange(tstzrange(d.started_at, d.ended_at)) - m.t end) as p(u)
  where d.ended_at > d.started_at
    and case when d.source = 'file' then not m.t @> tstzrange(d.started_at, d.ended_at)
             else m.t && tstzrange(d.started_at, d.ended_at) or (d.is_open and m.t && tstzrange(d.ended_at, null)) end;
