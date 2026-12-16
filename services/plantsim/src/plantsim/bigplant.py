"""Big plant (brief 220): a year of one company's data, to measure how fast the app is before a real pilot does.

1 company, 3 plants, 30 lines, 300 machines. 1-second machine signals are stored the way the API stores what a
collector sends (rules.signals, brief 113): stops as ``downtime_event`` rows, counts as one ``production_run`` per
machine per hour, and the raw signals of the last day in ``connection_signal`` (one reading a minute, not one a
second). Plus ~200,000 stops, 50,000 tickets with comments, 5,000 work orders, incidents, projects and the line
book's history.

Everything is SIMULATED and made up. Written with set-based SQL into OUR database only (it connects as the database
owner); nothing here talks to a PLC, MES or CMMS. Deterministic: ids are md5 of (seed, kind, number) and every value
is arithmetic on the row number, so the same (seed, scale, anchor) gives the same rows.

    python -m plantsim.bigplant --database-url postgresql://.../perf --scale 0.1

``scale`` shortens the history (and the number of stops, tickets and work orders with it); plants, lines and
machines stay the same, so pages have the same shape as at full size. History is never shorter than 42 days (the
weekly review reads five weeks).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

TENANT_NAME = "Big plant (synthetic)"
PLANTS = 3
LINES = 30
MACHINES = 300
PEOPLE = 24
FULL_STOPS = 200_000
FULL_TICKETS = 50_000
FULL_WORK_ORDERS = 5_000
FULL_INCIDENTS = 5_000
FULL_BOOK_CHANGES = 6_000
# fault codes are (n + n // MACHINES) % 24, so every machine sees all of them over the year


@dataclass(frozen=True)
class BigSpec:
    scale: float = 1.0
    seed: int = 220

    @property
    def days(self) -> int:
        return max(42, round(365 * self.scale))

    def _part(self, full: int) -> int:
        return round(full * min(self.days, 365) / 365)

    @property
    def stops(self) -> int:
        return self._part(FULL_STOPS)

    @property
    def tickets(self) -> int:
        return self._part(FULL_TICKETS)

    @property
    def work_orders(self) -> int:
        return self._part(FULL_WORK_ORDERS)

    @property
    def incidents(self) -> int:
        return self._part(FULL_INCIDENTS)

    @property
    def book_changes(self) -> int:
        return self._part(FULL_BOOK_CHANGES)


@dataclass
class BigPlant:
    tenant_id: str
    user_id: str
    plant_ids: list[str] = field(default_factory=list)
    line_ids: list[str] = field(default_factory=list)          # in line-number order; lines[i] is in plants[i % 3]
    machine_ids: list[str] = field(default_factory=list)       # machines[k] is on lines[k % 30]
    counts: dict[str, int] = field(default_factory=dict)


def uid(seed: int, kind: str, n: int) -> str:
    """The id of row ``n`` of ``kind``: the same as the SQL expression ``md5('seed:kind:n')::uuid``."""
    return str(uuid.UUID(hashlib.md5(f"{seed}:{kind}:{n}".encode()).hexdigest()))  # noqa: S324 - an id, not a secret


def _md5(kind: str, expr: str) -> str:
    return f"md5(%(seed)s::text || ':{kind}:' || ({expr})::text)::uuid"


COUNTED = ("machine", "device", "downtime_event", "production_run", "ticket", "ticket_event", "work_order",
           "incident", "book_change", "book_section_version", "connection_signal")


def _describe(conn, spec: BigSpec, tid: str) -> BigPlant:
    counts = {t: conn.execute(f"select count(*) from {t} where tenant_id = %s", (tid,)).fetchone()[0] for t in COUNTED}
    return BigPlant(tid, uid(spec.seed, "user", 0), [uid(spec.seed, "plant", i) for i in range(PLANTS)],
                    [uid(spec.seed, "line", i) for i in range(LINES)],
                    [uid(spec.seed, "machine", i) for i in range(MACHINES)], counts)


def seed_big(url: str, spec: BigSpec = BigSpec(), *, anchor: Optional[datetime] = None, log=print) -> BigPlant:
    """Fill ``url`` (a libpq URL of a migrated, throwaway database) once; a second call finds the company and
    returns it. ``anchor`` is "now" for the data (default: this hour, so "this week" and "live" have rows)."""
    import psycopg

    anchor = (anchor or datetime.now(timezone.utc)).replace(minute=0, second=0, microsecond=0)
    with psycopg.connect(url) as conn:
        found = conn.execute("select id from tenant where name = %s", (TENANT_NAME,)).fetchone()
        if found:
            return _describe(conn, spec, str(found[0]))
        tid = uid(spec.seed, "tenant", 0)
        days, start = spec.days, anchor - timedelta(days=spec.days)
        p: dict[str, Any] = {
            "seed": spec.seed, "t": tid, "u": uid(spec.seed, "user", 0), "now": anchor, "start": start,
            "days": days, "hours": days * 24, "span": days * 86400, "plants": PLANTS, "lines": LINES,
            "machines": MACHINES, "people": PEOPLE, "stops": spec.stops, "tickets": spec.tickets,
            "wos": spec.work_orders, "incidents": spec.incidents, "changes": spec.book_changes,
        }
        for label, sql in STEPS:
            t0 = time.perf_counter()
            conn.execute(sql, p)
            log(f"bigplant: {label} {time.perf_counter() - t0:.1f}s")
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("vacuum analyze")          # index-only scans and honest planner estimates, as autovacuum would
        return _describe(conn, spec, tid)


# ---- the steps, in foreign-key order ----------------------------------------------------------


def _person(expr: str) -> str:
    return _md5("user", f"({expr}) %% %(people)s")


def _name(expr: str) -> str:
    return f"'Person ' || (({expr}) %% %(people)s + 1)"


_LINE_OF_K = _md5("line", "k %% %(lines)s")
_PLANT_OF_K = _md5("plant", "(k %% %(lines)s) %% %(plants)s")
_FAULTS = "(array['jam at star wheel','servo overcurrent','low air pressure','encoder loss','guard open','label web break'])"

STEPS: list[tuple[str, str]] = [
    ("users", f"insert into auth.users (id) select {_md5('user', 'g')} from generate_series(0, %(people)s - 1) g "
              "on conflict do nothing"),
    ("tenant", "insert into tenant (id, name) values (%(t)s, '" + TENANT_NAME + "')"),
    ("owner", "insert into tenant_member (tenant_id, user_id, role) values (%(t)s, %(u)s, 'owner')"),
    ("members", f"insert into tenant_member (tenant_id, user_id, role) select %(t)s, {_md5('user', 'g')}, 'member' "
                "from generate_series(1, %(people)s - 1) g"),
    ("plants", f"insert into plant (id, tenant_id, name) select {_md5('plant', 'g')}, %(t)s, 'Plant ' || (g + 1) "
               "from generate_series(0, %(plants)s - 1) g"),
    ("lines", f"insert into line (id, tenant_id, plant_id, name) select {_md5('line', 'g')}, %(t)s, "
              f"{_md5('plant', 'g %% %(plants)s')}, 'Line ' || lpad((g + 1)::text, 2, '0') "
              "from generate_series(0, %(lines)s - 1) g"),
    ("machines", f"insert into machine (id, tenant_id, line_id, name, criticality) select {_md5('machine', 'k')}, %(t)s, "
                 f"{_LINE_OF_K}, 'M' || lpad(k::text, 4, '0'), 1 + k %% 5 from generate_series(0, %(machines)s - 1) k"),
    ("panels", f"insert into panel (id, tenant_id, machine_id, name) select {_md5('panel', 'k')}, %(t)s, "
               f"{_md5('machine', 'k')}, 'Main panel' from generate_series(0, %(machines)s - 1) k"),
    ("devices", "insert into device (tenant_id, panel_id, raw_catalog_number, name, slot, source) "
                f"select %(t)s, {_md5('panel', 'k')}, "
                "(array['1756-L83E','1756-IB16','1756-OB16','1734-AENT','25B-D010N104','2094-BC02-M02',"
                "'1769-L33ER','6ES7515-2AM02-0AB0'])[1 + (k + i) %% 8], 'Device ' || i, i, 'manual' "
                "from generate_series(0, %(machines)s - 1) k, generate_series(1, 12) i"),
    ("storerooms", f"insert into storeroom (id, tenant_id, plant_id, name) select {_md5('room', 'g')}, %(t)s, "
                   f"{_md5('plant', 'g')}, 'Main stores' from generate_series(0, %(plants)s - 1) g"),
    ("stock", "insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, raw_description, quantity, bin, "
              f"manufacturer) select %(t)s, {_md5('room', 'g %% %(plants)s')}, 'P-' || lpad(g::text, 5, '0'), "
              "'Synthetic spare ' || g, g %% 7, 'B' || (g %% 120), 'Rockwell Automation' from generate_series(1, 6000) g"),
    ("line setup", "insert into line_setup (line_id, tenant_id, step, finished_at) "
                   f"select {_md5('line', 'g')}, %(t)s, 5, %(start)s from generate_series(0, %(lines)s - 1) g"),
    ("calendars", "insert into line_shift_calendar (line_id, tenant_id, tz, shifts) "
                  f"select {_md5('line', 'g')}, %(t)s, 'UTC', "
                  """'[{"name":"A","start":"06:00","end":"14:00","days":[0,1,2,3,4,5,6]},"""
                  """{"name":"B","start":"14:00","end":"22:00","days":[0,1,2,3,4,5,6]},"""
                  """{"name":"C","start":"22:00","end":"06:00","days":[0,1,2,3,4,5,6]}]'::jsonb """
                  "from generate_series(0, %(lines)s - 1) g"),
    ("stations", f"insert into line_station (id, tenant_id, line_id, name, position, is_bottleneck) "
                 f"select {_md5('station', 'k')}, %(t)s, {_LINE_OF_K}, 'Station ' || (k / %(lines)s + 1), k / %(lines)s, "
                 "k / %(lines)s = 3 from generate_series(0, %(machines)s - 1) k"),
    ("station machines", f"insert into station_machine (machine_id, tenant_id, station_id) select {_md5('machine', 'k')}, "
                         f"%(t)s, {_md5('station', 'k')} from generate_series(0, %(machines)s - 1) k"),
    # one stop per (machine, slot): evenly spread over the history, never overlapping, deterministic jitter
    ("stops", f"""
        insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at,
                                    reason_code, reason_text, planned)
        select {_md5('stop', 'g')}, %(t)s, {_LINE_OF_K}, {_md5('machine', 'k')}, 'big|' || g, ts,
               ts + make_interval(secs => 60 + (g * 37) %% 1500),
               'F' || ((g + g / %(machines)s) %% 24), ({_FAULTS})[1 + g %% 6], g %% 11 = 0
          from (select g, g %% %(machines)s as k, g / %(machines)s as slot from generate_series(0, %(stops)s - 1) g) s
          cross join lateral (select %(start)s::timestamptz + make_interval(secs =>
                (s.slot + ((s.g * 7919) %% 997) / 1000.0) * %(span)s::float8
                / ceil(%(stops)s::float8 / %(machines)s))) x(ts)"""),
    ("production hours", f"""
        insert into production_run (tenant_id, line_id, machine_id, natural_key, shift, started_at, ended_at,
                                    good_count, scrap_count, ideal_cycle_seconds)
        select %(t)s, {_LINE_OF_K}, {_md5('machine', 'k')}, 'big|' || k || '|' || h,
               (array['A','B','C'])[1 + (((extract(hour from ts)::int + 18) %% 24) / 8)],
               ts, ts + interval '1 hour', 2400 + (k * 13 + h * 7) %% 600, (k + h) %% 25, 1.0
          from generate_series(0, %(hours)s - 1) h cross join generate_series(0, %(machines)s - 1) k
          cross join lateral (select %(start)s::timestamptz + make_interval(hours => h)) x(ts)"""),
    ("connections", "insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, last_seen) "
                    f"select {_md5('conn', 'g')}, %(t)s, {_md5('line', 'g')}, 'opcua', 'Line PLC (synthetic)', 'on', "
                    "%(now)s from generate_series(0, %(lines)s - 1) g"),
    ("signal maps", "insert into signal_map (id, tenant_id, connection_id, address, machine_id, role, last_value, last_seen) "
                    f"select {_md5('sig', 'k * 2 + r')}, %(t)s, {_md5('conn', 'k %% %(lines)s')}, "
                    f"'M' || k || '.' || (array['state','good'])[1 + r], {_md5('machine', 'k')}, "
                    "(array['run_state','good_count'])[1 + r], (array['running','1000'])[1 + r], %(now)s "
                    "from generate_series(0, %(machines)s - 1) k, generate_series(0, 1) r"),
    ("signals (last day)", "insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num) "
                           f"select {_md5('raw', 'm * 300 + k')}, %(t)s, {_md5('conn', 'k %% %(lines)s')}, "
                           "'M' || k || '.good', %(now)s::timestamptz - make_interval(mins => m), 100000 - m * 40 "
                           "from generate_series(0, 1439) m, generate_series(0, %(machines)s - 1) k"),
    ("live sources", f"""
        insert into live_source (id, tenant_id, kind, machine_id, last_seen, state, state_since)
        select {_md5('live', 'k')}, %(t)s, 'opcua', {_md5('machine', 'k')}, %(now)s,
               case when k %% 17 = 0 then 'faulted' else 'running' end, %(now)s::timestamptz - make_interval(mins => k %% 90)
          from generate_series(0, %(machines)s - 1) k"""),
    ("teams", "insert into team (id, tenant_id, plant_id, name, position) "
              f"select {_md5('team', 'g')}, %(t)s, {_md5('plant', 'g / 4')}, "
              "(array['Maintenance','Controls','Quality','Production'])[1 + g %% 4], g %% 4 "
              "from generate_series(0, %(plants)s * 4 - 1) g"),
    ("team members", f"insert into team_member (team_id, tenant_id, user_id, user_name) "
                     f"select {_md5('team', 'g / 6')}, %(t)s, {_person('g')}, {_name('g')} "
                     "from generate_series(0, %(plants)s * 4 * 6 - 1) g on conflict do nothing"),
    # ticket g is on machine g % 300, opened at an even step through the history (higher number = newer).
    # The newest ~4% are open; the rest are done or verified.
    ("tickets", f"""
        insert into ticket (id, tenant_id, plant_id, number, title, description, kind, status, priority, owner_id,
                            owner_name, team_id, team, line_id, machine_id, due_on, wait_reason, close_reason,
                            fault_code, stop_minutes, created_by, created_by_name, created_at, updated_at)
        select {_md5('ticket', 'g')}, %(t)s, {_PLANT_OF_K},
               1001 + (row_number() over (partition by (k %% %(lines)s) %% %(plants)s order by g))::int - 1,
               ({_FAULTS})[1 + g %% 6] || ' on M' || lpad(k::text, 4, '0'),
               'Synthetic ticket ' || g || ': the machine stopped and was restarted by hand.',
               (array['work_order','quality_hold','rework','controls_check','follow_up','improvement'])[1 + g %% 6],
               st, (array['urgent','high','normal','low'])[1 + (g / 3) %% 4], {_person('g')}, {_name('g')},
               {_md5('team', '((k %% %(lines)s) %% %(plants)s) * 4 + g %% 4')},
               (array['Maintenance','Controls','Quality','Production'])[1 + g %% 4],
               {_LINE_OF_K}, {_md5('machine', 'k')}, (ts + interval '7 days')::date,
               case when st = 'waiting' then (array['parts','vendor','approval'])[1 + g %% 3] end,
               case when st in ('done','verified') then 'fixed' end,
               case when (g / %(lines)s) %% 5 < 2 then 'F' || ((g + g / %(machines)s) %% 24) end, g %% 45, {_person('g + 1')}, {_name('g + 1')}, ts,
               ts + interval '5 hours'
          from (select g, g %% %(machines)s as k from generate_series(0, %(tickets)s - 1) g) s
          cross join lateral (select %(start)s::timestamptz
                                     + make_interval(secs => s.g * (%(span)s::float8 - 86400) / %(tickets)s)) x(ts)
          cross join lateral (select case when s.g < %(tickets)s * 0.96
                                          then case when (s.g / %(lines)s) %% 3 = 0 then 'verified' else 'done' end
                                          else (array['new','todo','in_progress','waiting'])[1 + s.g %% 4] end) y(st)"""),
    ("ticket counters", "insert into ticket_counter (tenant_id, plant_id, last_number) "
                        "select tenant_id, plant_id, max(number) from ticket where tenant_id = %(t)s group by 1, 2"),
    ("assignees", f"insert into ticket_assignee (ticket_id, tenant_id, user_id, user_name) select {_md5('ticket', 'g')}, "
                  f"%(t)s, {_person('g + 2')}, {_name('g + 2')} from generate_series(0, %(tickets)s - 1) g"),
    ("followers", f"insert into ticket_follower (ticket_id, tenant_id, user_id, user_name) select {_md5('ticket', 'g')}, "
                  f"%(t)s, {_person('g + d')}, {_name('g + d')} from generate_series(0, %(tickets)s - 1) g, "
                  "generate_series(0, 2) d on conflict do nothing"),
    ("created events", "insert into ticket_event (id, tenant_id, ticket_id, kind, text, by_user, by_name, at) "
                       f"select {_md5('ev0', 'number::text || plant_id::text')}, tenant_id, id, 'created', 'Created', "
                       "created_by, created_by_name, created_at from ticket where tenant_id = %(t)s"),
    ("comments", f"""
        insert into ticket_event (id, tenant_id, ticket_id, kind, text, body, by_user, by_name, at)
        select {_md5('comment', 't.number::text || t.plant_id::text || i::text')}, t.tenant_id, t.id, 'comment', 'Comment',
               (array['Checked the sensor, it was dirty.','Ordered the spare, due Friday.','Still happening on nights.',
                      'Reset the drive and watched it for an hour.','Parameter was wrong after changeover.'])
                 [1 + (t.number + i) %% 5], {_person('t.number + i')}, {_name('t.number + i')},
               t.created_at + make_interval(mins => 30 * i)
          from ticket t cross join lateral generate_series(1, 1 + t.number %% 3) i where t.tenant_id = %(t)s"""),
    ("status events", f"""
        insert into ticket_event (id, tenant_id, ticket_id, kind, text, by_user, by_name, at)
        select {_md5('status', 't.number::text || t.plant_id::text || i::text')}, t.tenant_id, t.id, 'status',
               (array['Status: In progress → Done','Status: Done → Verified'])[i], t.owner_id, t.owner_name,
               t.created_at + make_interval(hours => 4 * i)
          from ticket t cross join lateral generate_series(1, case t.status when 'verified' then 2 else 1 end) i
         where t.tenant_id = %(t)s and t.status in ('done','verified')"""),
    ("work orders", f"""
        insert into work_order (tenant_id, machine_id, opened_on, opened_at, closed_at, description, wo_type,
                                failure_code, downtime_minutes, source_format, external_id, match_status)
        select %(t)s, {_md5('machine', 'g %% %(machines)s')}, ts::date, ts,
               case when g >= %(wos)s - 300 then null else ts + interval '3 hours' end, 'Synthetic work order ' || g,
               (array['corrective','preventive','inspection','other'])[1 + g %% 4], 'F' || (g %% 24), g %% 240,
               'bigplant', 'WO-' || g, 'matched'
          from generate_series(0, %(wos)s - 1) g
          cross join lateral (select %(start)s::timestamptz
                                     + make_interval(secs => g * %(span)s::float8 / %(wos)s)) x(ts)"""),
    ("incidents", f"""
        insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code, started_at,
                              resolved_at, opened_by, fix_text, search_text)
        select {_md5('incident', 'g')}, %(t)s, {_md5('machine', 'k')}, {_LINE_OF_K},
               ({_FAULTS})[1 + g %% 6] || ' on M' || lpad(k::text, 4, '0'),
               case when g >= %(incidents)s - 120 then 'open' else 'resolved' end, 1 + g %% 4, 'F' || (g %% 24), ts,
               case when g >= %(incidents)s - 120 then null else ts + interval '2 hours' end, %(u)s,
               case when g >= %(incidents)s - 120 then null else 'Replaced the '
                    || (array['proximity sensor','drive fuse','air valve','encoder cable'])[1 + g %% 4] end,
               'Stop fault F' || (g %% 24) || ' ' || ({_FAULTS})[1 + g %% 6]
          from (select g, g %% %(machines)s as k from generate_series(0, %(incidents)s - 1) g) s
          cross join lateral (select %(start)s::timestamptz
                                     + make_interval(secs => s.g * %(span)s::float8 / %(incidents)s)) x(ts)"""),
    ("alarm maps", f"""
        insert into alarm_map (id, tenant_id, machine_id, alarm_number, alarm_text, fault_code, source_file,
                               source_format, source_row)
        select {_md5('alarm', 'k * 100 + i')}, %(t)s, {_md5('machine', 'k')}, i::text, ({_FAULTS})[1 + (k + i) %% 6],
               'F' || ((k + i) %% 24), 'synthetic-alarms.csv', 'generic', i
          from generate_series(0, %(machines)s - 1) k, generate_series(1, 20) i"""),
    ("fault codes", f"""
        insert into fault_code (id, tenant_id, machine_id, code, code_key, meaning, page, quote, origin)
        select {_md5('fault', 'k * 100 + i')}, %(t)s, {_md5('machine', 'k')}, 'F' || i, 'F' || i,
               ({_FAULTS})[1 + i %% 6], 1, 'Synthetic manual line for F' || i, 'rule'
          from generate_series(0, %(machines)s - 1) k, generate_series(0, 23) i"""),
    ("projects", f"""
        insert into project (id, tenant_id, line_id, title, kind, owner_name, owner_id, status, due_date, completed_on)
        select {_md5('project', 'g')}, %(t)s, {_md5('line', 'g %% %(lines)s')}, 'Improvement ' || g,
               (array['quick_fix','improvement','retrofit','capex','npi'])[1 + g %% 5], {_name('g')}, {_person('g')},
               (array['idea','planned','in_progress','done'])[1 + g %% 4], (%(now)s::timestamptz)::date + g %% 60,
               case when g %% 4 = 3 then (%(now)s::timestamptz)::date - g %% 90 end
          from generate_series(0, 599) g"""),
    ("pm tasks", f"""
        insert into pm_task (id, tenant_id, machine_id, line_id, title, interval_days, source, last_done_at)
        select {_md5('pm', 'k * 10 + i')}, %(t)s, {_md5('machine', 'k')}, {_LINE_OF_K}, 'Check ' || i, 7 * i, 'person',
               %(now)s::timestamptz - make_interval(days => (k + i) %% 30)
          from generate_series(0, %(machines)s - 1) k, generate_series(1, 6) i"""),
    # line book: a plant page, a page per line and machine, three sections each, and a year of published changes
    ("book pages", f"""
        insert into book_page (id, tenant_id, plant_id, line_id, machine_id, kind, title)
        select {_md5('page', 'n')}, %(t)s,
               case when n < %(plants)s then {_md5('plant', 'n')}
                    when n < %(plants)s + %(lines)s then {_md5('plant', '(n - %(plants)s) %% %(plants)s')}
                    else {_md5('plant', '((n - %(plants)s - %(lines)s) %% %(lines)s) %% %(plants)s')} end,
               case when n < %(plants)s then null
                    when n < %(plants)s + %(lines)s then {_md5('line', 'n - %(plants)s')}
                    else {_md5('line', '(n - %(plants)s - %(lines)s) %% %(lines)s')} end,
               case when n >= %(plants)s + %(lines)s then {_md5('machine', 'n - %(plants)s - %(lines)s')} end,
               case when n < %(plants)s then 'plant' when n < %(plants)s + %(lines)s then 'line' else 'machine' end,
               'Page ' || n
          from generate_series(0, %(plants)s + %(lines)s + %(machines)s - 1) n"""),
    ("book sections", f"""
        insert into book_section (id, tenant_id, page_id, position, type, title, content_kind, content, version,
                                  updated_at)
        select {_md5('section', 'n * 3 + i')}, %(t)s, {_md5('page', 'n')}, i,
               (array['overview','settings','safety'])[1 + i], (array['Overview','Settings','Safety'])[1 + i],
               'rich_text', jsonb_build_object('text', repeat('Synthetic procedure text. ', 20)), 1, %(start)s
          from generate_series(0, %(plants)s + %(lines)s + %(machines)s - 1) n, generate_series(0, 2) i"""),
    ("book changes", f"""
        insert into book_change (id, tenant_id, plant_id, ref, kind, section_id, page_id, section_type, status, title,
                                 requested_by, requested_by_name, created_at, published_at, published_version,
                                 updated_at)
        select {_md5('change', 'g')}, %(t)s, {_md5('plant', '((g %% %(lines)s)) %% %(plants)s')}, 'CR-' || g, 'edit',
               {_md5('section', '(%(plants)s + g %% %(lines)s) * 3 + (g / %(lines)s) %% 3')},
               {_md5('page', '%(plants)s + g %% %(lines)s')}, 'settings', 'published', 'Changed setting ' || g,
               {_person('g')}, {_name('g')}, ts - interval '1 day', ts, 2 + g / (%(lines)s * 3), ts
          from generate_series(0, %(changes)s - 1) g
          cross join lateral (select %(start)s::timestamptz
                                     + make_interval(secs => g * %(span)s::float8 / %(changes)s)) x(ts)"""),
    ("book versions", f"""
        insert into book_section_version (id, tenant_id, section_id, version, title, content, change_id, by_name,
                                          created_at)
        select {_md5('version', 'g')}, tenant_id, {_md5('section', '(%(plants)s + g %% %(lines)s) * 3 + (g / %(lines)s) %% 3')},
               2 + g / (%(lines)s * 3), 'Settings', '{{"text":"Synthetic version"}}'::jsonb, {_md5('change', 'g')},
               'Person 1', %(now)s
          from generate_series(0, %(changes)s - 1) g cross join (select %(t)s::uuid as tenant_id) t"""),
    ("book events", f"""
        insert into book_change_event (id, tenant_id, change_id, kind, body, by_name)
        select {_md5('cevent', 'g * 2 + i')}, %(t)s, {_md5('change', 'g')}, 'comment', 'Checked on the floor.', 'Person 2'
          from generate_series(0, %(changes)s - 1) g, generate_series(0, 1) i"""),
]


def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--database-url", required=True, help="libpq URL of a migrated, throwaway database")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=220)
    a = ap.parse_args(argv)
    t0 = time.perf_counter()
    got = seed_big(a.database_url, BigSpec(a.scale, a.seed))
    print(json.dumps({"tenant_id": got.tenant_id, "counts": got.counts, "seconds": round(time.perf_counter() - t0, 1)}))


if __name__ == "__main__":
    main()
