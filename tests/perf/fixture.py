"""Line-scale synthetic fixture (brief 111). One tenant: 1 plant, 3 lines, 500 machines, 50,000 work orders,
5,000 storeroom parts, 2 years of KPIs (one production run per machine per day, ~2 stops per machine per week),
and 5,000 resolved incidents with searchable text. All names and numbers are made up.

Seeded with set-based SQL (generate_series) as the database owner, so it takes seconds, not minutes; the API
then reads it through RLS like any tenant. ``seed`` is idempotent: a second call finds the tenant by name.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import text

TENANT_NAME = "Perf line-scale (synthetic)"


@dataclass(frozen=True)
class Spec:
    lines: int = 3
    machines: int = 500
    work_orders: int = 50_000
    parts: int = 5_000
    kpi_days: int = 730
    stops_per_machine_week: int = 2
    incidents: int = 5_000


@dataclass
class Fixture:
    tenant_id: str
    user_id: str
    plant_id: str
    line_ids: list[str] = field(default_factory=list)
    machine_ids: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


def _ids(conn, tid) -> Fixture:
    user = conn.execute(text("select user_id from tenant_member where tenant_id = :t and role = 'owner'"),
                        {"t": tid}).scalar_one()
    plant = conn.execute(text("select id from plant where tenant_id = :t"), {"t": tid}).scalar_one()
    lines = [str(r[0]) for r in conn.execute(text("select id from line where tenant_id = :t order by name"), {"t": tid})]
    machines = [str(r[0]) for r in conn.execute(text("select id from machine where tenant_id = :t order by name"),
                                                {"t": tid})]
    counts = {t: conn.execute(text(f"select count(*) from {t} where tenant_id = :t"), {"t": tid}).scalar_one()
              for t in ("machine", "work_order", "storeroom_item", "production_run", "downtime_event", "incident")}
    return Fixture(str(tid), str(user), str(plant), lines, machines, counts)


def seed(engine, spec: Spec = Spec()) -> Fixture:
    with engine.begin() as conn:
        tid = conn.execute(text("select id from tenant where name = :n"), {"n": TENANT_NAME}).scalar()
        if tid is not None:
            return _ids(conn, tid)
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": TENANT_NAME}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        p = {"t": tid, "u": uid}
        conn.execute(text("insert into plant (tenant_id, name) values (:t, 'Plant North')"), p)
        conn.execute(text("""
            insert into line (tenant_id, plant_id, name)
            select :t, (select id from plant where tenant_id = :t), 'Line ' || g from generate_series(1, :n) g"""),
                     {**p, "n": spec.lines})
        conn.execute(text("""
            with l as (select id, row_number() over (order by name) - 1 as k from line where tenant_id = :t)
            insert into machine (tenant_id, line_id, name)
            select :t, l.id, 'M' || lpad(g::text, 4, '0')
              from generate_series(0, :n - 1) g join l on l.k = g % :lines"""),
                     {**p, "n": spec.machines, "lines": spec.lines})
        # machines numbered for joins below
        conn.execute(text("create temporary table pm on commit drop as select id, line_id, "
                          "(row_number() over (order by name) - 1)::int as k from machine where tenant_id = :t"), p)
        conn.execute(text("create index on pm (k)"))
        conn.execute(text("""
            insert into storeroom (tenant_id, plant_id, name)
            values (:t, (select id from plant where tenant_id = :t), 'Main stores')"""), p)
        conn.execute(text("""
            insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, raw_description, quantity, bin,
                                        manufacturer)
            select :t, (select id from storeroom where tenant_id = :t), 'P-' || lpad(g::text, 5, '0'),
                   'Synthetic spare ' || g, g % 7, 'B' || (g % 120), 'Rockwell Automation'
              from generate_series(1, :n) g"""), {**p, "n": spec.parts})
        conn.execute(text("""
            insert into work_order (tenant_id, machine_id, opened_on, opened_at, closed_at, description, wo_type,
                                    failure_code, downtime_minutes, source_format, external_id, match_status)
            select :t, pm.id, (ts)::date, ts, ts + interval '3 hours', 'Synthetic work order ' || g,
                   (array['corrective', 'preventive', 'inspection', 'other'])[1 + g % 4], 'F' || (g % 40),
                   g % 240, 'perf', 'WO-' || g, 'matched'
              from generate_series(1, :n) g
              join pm on pm.k = g % :m
              cross join lateral (select now() - make_interval(hours => (g * 7919) % (730 * 24))) x(ts)"""),
                     {**p, "n": spec.work_orders, "m": spec.machines})
        conn.execute(text("""
            insert into production_run (tenant_id, line_id, machine_id, natural_key, shift, started_at, ended_at,
                                        good_count, scrap_count, ideal_cycle_seconds)
            select :t, pm.line_id, pm.id, pm.id || '|' || d, (array['A', 'B', 'C'])[1 + (d % 3)],
                   date_trunc('day', now()) - make_interval(days => d) + interval '6 hours',
                   date_trunc('day', now()) - make_interval(days => d) + interval '14 hours',
                   900 + (pm.k * 13 + d) % 300, (pm.k + d) % 25, 25.0
              from pm cross join generate_series(0, :days - 1) d"""), {**p, "days": spec.kpi_days})
        weeks = spec.kpi_days // 7
        conn.execute(text("""
            insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at,
                                        reason_code, reason_text, planned)
            select :t, pm.line_id, pm.id, pm.id || '|' || w || '|' || i,
                   ts, ts + make_interval(mins => 5 + (pm.k + w * 3 + i) % 90),
                   'R' || ((pm.k + w + i) % 12), 'Synthetic stop', (pm.k + w + i) % 9 = 0
              from pm cross join generate_series(0, :weeks - 1) w cross join generate_series(1, :per) i
              cross join lateral (select date_trunc('week', now()) - make_interval(weeks => w)
                                         + make_interval(hours => 7 + i * 30 + pm.k % 5)) x(ts)"""),
                     {**p, "weeks": weeks, "per": spec.stops_per_machine_week})
        conn.execute(text("""
            insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code,
                                  started_at, resolved_at, opened_by, fix_text, search_text)
            select gen_random_uuid(), :t, pm.id, pm.line_id, 'Stop on ' || pm.k || ' fault F' || (g % 40),
                   'resolved', 1 + g % 4, 'F' || (g % 40), ts, ts + interval '2 hours', :u,
                   'Replaced ' || (array['proximity sensor', 'drive fuse', 'air valve', 'encoder cable'])[1 + g % 4],
                   'Stop fault F' || (g % 40) || ' ' ||
                   (array['jam at star wheel', 'servo overcurrent', 'low air pressure', 'encoder loss'])[1 + g % 4]
              from generate_series(1, :n) g join pm on pm.k = g % :m
              cross join lateral (select now() - make_interval(hours => (g * 104729) % (730 * 24))) x(ts)"""),
                     {**p, "n": spec.incidents, "m": spec.machines})
        for t in ("work_order", "production_run", "downtime_event", "incident", "storeroom_item", "machine"):
            conn.execute(text(f"analyze {t}"))
        return _ids(conn, tid)
