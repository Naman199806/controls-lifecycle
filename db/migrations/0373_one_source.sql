-- 0373 One source at a time (brief 373). Additive only.
--
-- A line can have two records of the same days: what a live connection read and the plant's own export. THE RULE, in
-- this file and nowhere else: for a line and a stretch of time one source counts. Live where it was read; the export
-- where it was not. Never both, never an average. A person may choose the export for a stretch (line_source_choice).
-- Repairs from the maintenance system are another kind of record and are not touched (rules.downtime chooses those).
--
--  * line_export_time(line): where live was read (`read`, less the chosen stretches), which is where the export's rows
--    do not count; and the time in which the export counts, for counts and for stops apart, which is where live rows do
--    not. That is where the export has something, less `read`. Nothing is added up for a line where live never wrote or
--    reported anything, and the export only from the first live moment on: a year of files before it costs nothing.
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

create index production_run_export_idx on production_run (line_id, started_at) where connection_id is null;
create index downtime_event_export_idx on downtime_event (line_id, started_at) where source = 'file';
create index downtime_event_live_idx on downtime_event (line_id, started_at) where source <> 'file';
create index production_run_live_idx on production_run (line_id, started_at) where connection_id is not null;

create function line_export_time(p_line uuid, out runs tstzmultirange, out stops tstzmultirange, out read tstzmultirange)
language plpgsql stable set search_path = public as $$
declare
  since timestamptz;      -- the first moment at which live could matter
  live tstzmultirange;    -- where live was read
  chosen tstzmultirange;  -- where a person chose the export
begin
  runs := '{}';
  stops := '{}';
  read := '{}';
  -- the first row live wrote, or the first moment it reported; neither: the export is all there is
  select least(
    (select min(started_at) from production_run where line_id = p_line and connection_id is not null),
    (select min(started_at) from downtime_event where line_id = p_line and source <> 'file'),
    (select min(c.created_at) from connection c where c.line_id = p_line
       and exists (select 1 from connection_reading r where r.connection_id = c.id))) into since;
  if since is null then
    return;
  end if;
  since := least(since, (select min(created_at) from connection where line_id = p_line));

  select coalesce(range_agg(z.m), '{}') into live from (
    -- what each connection read, less what it could not
    select (coalesce(rd.m, '{}') - coalesce(gp.m, '{}')) * tstzmultirange(tstzrange(c.created_at, null)) as m
    from connection c
    left join lateral (select min(started_at) as at from connection_reading where connection_id = c.id) f on true
    cross join lateral (
      select range_agg(q.r) as m from (
        select tstzrange(started_at, until_at) r from connection_reading where connection_id = c.id
        union all
        select tstzrange(p.started_at, least(p.ended_at, f.at)) from production_run p
          where p.connection_id = c.id and (f.at is null or p.started_at < f.at)
        union all
        select tstzrange(d.started_at, least(d.ended_at, f.at)) from downtime_event d
          where d.connection_id = c.id and (f.at is null or d.started_at < f.at)) q) rd
    cross join lateral (
      select range_agg(tstzrange(started_at, ended_at)) as m from connection_gap where connection_id = c.id) gp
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
  read := live - chosen;

  -- a line's machines share their shifts: each period once
  select coalesce(range_agg(tstzrange(e.started_at, e.ended_at)), '{}') into runs from (
    select distinct started_at, ended_at from production_run
    where line_id = p_line and connection_id is null and ended_at > since) e;
  -- for stops, what its stop log and its counts cover, as a few long spans: one begins where more than 24 quiet hours
  -- lie before a record
  select coalesce(range_agg(tstzrange(i.a, i.b)), '{}') into stops from (
    select min(q.started_at) as a, max(q.ended_at) as b from (
      select w.started_at, w.ended_at, sum(w.begins) over (order by w.started_at, w.ended_at) as span from (
        select started_at, ended_at, coalesce((started_at > interval '24 hours' + max(ended_at) over (
                 order by started_at, ended_at rows between unbounded preceding and 1 preceding))::int, 1) as begins
        from (select started_at, ended_at from downtime_event
              where line_id = p_line and source = 'file' and ended_at > since - interval '24 hours'
              union all
              -- only where there is a stop log at all: a line whose export is counts alone keeps its live stops
              select started_at, ended_at from production_run
              where line_id = p_line and connection_id is null and ended_at > since - interval '24 hours'
                and exists (select 1 from downtime_event where line_id = p_line and source = 'file')) l) w) q
    group by q.span) i;

  runs := runs - read;
  stops := stops - read;
end $$;

-- The lines that hold both sources, with what line_export_time gives for each.
create function export_time_by_line()
returns table (line_id uuid, runs tstzmultirange, stops tstzmultirange, read tstzmultirange)
language plpgsql stable rows 5 set search_path = public as $$
begin
  -- nothing live in sight: the usual answer, at no cost
  if not exists (select 1 from connection) and not exists (select 1 from live_source) then
    return;
  end if;
  return query
    select l.id, e.runs, e.stops, e.read
    from (select y.id from (
            select x.id from line x
            where exists (select 1 from connection c join connection_reading g on g.connection_id = c.id
                          where c.line_id = x.id)
               or exists (select 1 from production_run r where r.line_id = x.id and r.connection_id is not null)
               or exists (select 1 from downtime_event d where d.line_id = x.id and d.source <> 'file')
            offset 0) y                                -- live first: most lines end here
          -- min(), not exists: through the export's index, where exists reads the whole table looking for a first row
          where (select min(r.started_at) from production_run r where r.line_id = y.id and r.connection_id is null) is not null
             or (select min(d.started_at) from downtime_event d where d.line_id = y.id and d.source = 'file') is not null
          offset 0) l                                  -- the time is worked out only for lines that have both
    cross join lateral line_export_time(l.id) e;
end $$;

-- A line's rows that lie across a change of source, found from the changes. Functions, so that the planner takes them
-- for the handful they are: written into the views they priced every read high enough to be JIT-compiled.
create function runs_across(p_line uuid, p_runs tstzmultirange, p_read tstzmultirange) returns setof uuid
language plpgsql stable rows 5 set search_path = public as $$
begin
  return query
    select distinct x.id
    from (select * from unnest(p_runs) union all select * from unnest(p_read)) b(u)
    cross join lateral (values (lower(u)), (upper(u))) v(at)
    cross join lateral (select r.id from production_run r where r.line_id = p_line and r.started_at < v.at
                        and r.started_at > v.at - interval '31 days' and r.ended_at > v.at) x;
end $$;

-- also the open live stop that the export takes over from after what is stored
create function stops_across(p_line uuid, p_stops tstzmultirange, p_read tstzmultirange) returns setof uuid
language plpgsql stable rows 5 set search_path = public as $$
begin
  return query
    select x.id
    from (select * from unnest(p_stops) union all select * from unnest(p_read)) b(u)
    cross join lateral (values (lower(u)), (upper(u))) v(at)
    cross join lateral (select d.id from downtime_event d where d.line_id = p_line and d.started_at < v.at
                        and d.started_at > v.at - interval '31 days' and d.ended_at > v.at) x
    union
    select d.id from downtime_event d
    where d.line_id = p_line and d.is_open and p_stops && tstzrange(d.ended_at, null);
end $$;

-- security_invoker: the caller's row-level security applies, as on the tables.
-- Each view is the rows taken whole (from the table, so its indexes serve them) and, on a line with both sources, the
-- few that lie across a change of source, cut. Those are found from the changes, not by looking at every row. A row
-- longer than 31 days that lies across one is taken as starting 31 days before it at the earliest.
create view production_counted with (security_invoker = true) as
  with m_all as materialized (select line_id, runs as t, read from export_time_by_line()),
  across as materialized (select x.id from m_all m cross join lateral runs_across(m.line_id, m.t, m.read) x(id))
  select r.id, r.tenant_id, r.import_id, r.line_id, r.machine_id, r.line_ref, r.machine_ref, r.natural_key, r.shift,
         r.started_at, r.ended_at, r.good_count, r.scrap_count, r.ideal_cycle_seconds, r.source_row, r.match_method,
         r.match_reason, r.created_at, r.connection_id, r.trace, r.plant_availability, r.plant_performance,
         r.plant_quality, r.plant_oee, r.ideal_cycle_basis
  from production_run r
  -- whole: one source on the line, an export row clear of what live read, or a live row clear of the export's time
  where not exists (select 1 from m_all m where m.line_id = r.line_id
                    and case when r.connection_id is null then m.read && tstzrange(r.started_at, r.ended_at)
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
    tstzmultirange(tstzrange(r.started_at, r.ended_at))
    - case when r.connection_id is null then m.read else m.t end) as p(u)
  where case when r.connection_id is null then m.read && tstzrange(r.started_at, r.ended_at)
             else m.t && tstzrange(r.started_at, r.ended_at) end;

-- A stop with no length counts or not as its moment does. An open stop stays open only while the export does not take
-- over after what is stored.
create view downtime_counted with (security_invoker = true) as
  with m_all as materialized (select line_id, stops as t, read from export_time_by_line()),
  across as materialized (select x.id from m_all m cross join lateral stops_across(m.line_id, m.t, m.read) x(id))
  select d.id, d.tenant_id, d.import_id, d.line_id, d.machine_id, d.line_ref, d.machine_ref, d.natural_key,
         d.started_at, d.ended_at, d.reason_code, d.reason_text, d.planned, d.source_row, d.match_method,
         d.match_reason, d.created_at, d.source, d.live_source_id, d.live_state, d.is_open, d.connection_id, d.trace,
         d.oee_loss
  from downtime_event d
  where not exists (select 1 from m_all m where m.line_id = d.line_id
                    and case when d.ended_at = d.started_at
                             then (case when d.source = 'file' then m.read else m.t end) @> d.started_at
                             when d.source = 'file' then m.read && tstzrange(d.started_at, d.ended_at)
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
    tstzmultirange(tstzrange(d.started_at, d.ended_at))
    - case when d.source = 'file' then m.read else m.t end) as p(u)
  where d.ended_at > d.started_at
    and case when d.source = 'file' then m.read && tstzrange(d.started_at, d.ended_at)
             else m.t && tstzrange(d.started_at, d.ended_at) or (d.is_open and m.t && tstzrange(d.ended_at, null)) end;
