"""Filtered reads by area (brief 346): one line of 60 machines with a year of stops, inside the overview budgets.

Its own small synthetic company next to the line-scale fixture: every name and number is made up.
"""
from __future__ import annotations

import time
import uuid

import pytest
from sqlalchemy import text

from tests.perf import gate

pytest.importorskip("fastapi")

TENANT = "Perf areas (synthetic)"
MACHINES = 60
RUNS, WARMUP = 15, 2


def _seed(engine):
    with engine.begin() as conn:
        uid, tid = uuid.uuid4(), uuid.uuid4()
        conn.execute(text("delete from tenant where name = :n"), {"n": TENANT})
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, :n)"), {"t": tid, "n": TENANT})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tid, "u": uid})
        p = {"t": tid, "n": MACHINES}
        plant = conn.execute(text("insert into plant (tenant_id, name) values (:t, 'Sample plant') returning id"), p).scalar_one()
        line = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'Sample line') returning id"),
                            {**p, "p": plant}).scalar_one()
        conn.execute(text("insert into machine (tenant_id, line_id, name) select :t, :l, 'Sample machine ' || lpad(g::text, 2, '0') "
                          "from generate_series(1, :n) g"), {**p, "l": line})
        # One stop per machine per day for a year, one run per machine per day, two tickets-worth of work orders a week.
        conn.execute(text("""
            insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, reason_text, planned)
            select :t, m.line_id, m.id, m.id || '|' || d, ts, ts + make_interval(mins => 3 + d % 40), 'R' || (d % 12), 'Synthetic stop', d % 9 = 0
              from machine m cross join generate_series(0, 364) d
              cross join lateral (select now() - make_interval(days => d, mins => 30 + d % 600)) x(ts)
             where m.tenant_id = :t"""), p)
        conn.execute(text("""
            insert into production_run (tenant_id, line_id, machine_id, natural_key, shift, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds)
            select :t, m.line_id, m.id, m.id || '|run|' || d, 'A', date_trunc('day', now()) - make_interval(days => d) + interval '1 hour',
                   date_trunc('day', now()) - make_interval(days => d) + interval '9 hours', 900, d % 25, 25.0
              from machine m cross join generate_series(0, 364) d where m.tenant_id = :t"""), p)
        for table in ("downtime_event", "production_run", "machine"):
            conn.execute(text(f"analyze {table}"))
    return str(uid), str(tid), str(plant), str(line)


@pytest.fixture(scope="module")
def area_client(engine):
    from api.core.auth import Principal
    from api.routes import focus, layout, line_areas, machines, rounds, shifts, stop_reasons
    from v3_harness import make_client

    import api.db

    api.db.get_engine = lambda: engine          # module-scoped: restored below
    uid, tid, plant, line = _seed(engine)
    c, who = make_client(focus.router, layout.router, line_areas.router, machines.router, rounds.router, shifts.router, stop_reasons.router)
    who.current = Principal("user", uid, tid, frozenset({"plant:read", "plant:write"}))
    ids = [m["id"] for m in c.get(f"/lines/{line}/machines?limit=100").json()["items"]]
    areas = [{"id": f"a{i + 1}", "name": name, "machine_ids": ids[i * 18:(i + 1) * 18]}
             for i, name in enumerate(("Filling", "Capping", "Packing"))]        # 6 machines in no area
    assert c.put(f"/lines/{line}/areas", json={"areas": areas}).status_code == 200
    report = c.post(f"/lines/{line}/shift-reports", json={"shift": "current"}).json()["id"]
    yield c, plant, line, report
    import importlib

    importlib.reload(api.db)
    with engine.begin() as conn:
        conn.execute(text("delete from tenant where id = :t"), {"t": tid})


READS = [
    ("filter", "/lines/{line}/area-filter", 300),
    ("home", "/focus/home?line_id={line}&area=a1", 300),
    ("stops_queue", "/lines/{line}/stop-reasons/queue?area=a1", 300),
    ("coverage", "/lines/{line}/stop-reasons/coverage?area=a1", 300),
    ("rounds", "/plants/{plant}/rounds?line_id={line}&area=a1", 300),
    ("compliance", "/plants/{plant}/rounds/compliance?line_id={line}&area=a1", 300),
    ("shift_area", "/shift-reports/{report}/area?area=a1", 300),
    ("numbers_week", "/lines/{line}/area-numbers?days=7", 500),
    ("numbers_year", "/lines/{line}/area-numbers?days=366", 500),
]


@pytest.mark.parametrize("name, path, budget", READS)
def test_filtered_read_is_inside_budget(area_client, name, path, budget):
    client, plant, line, report = area_client
    url = path.format(plant=plant, line=line, report=report)

    def once() -> float:
        out = []
        for i in range(RUNS + WARMUP):
            t = time.perf_counter()
            r = client.get(url)
            if i >= WARMUP:
                out.append((time.perf_counter() - t) * 1000)
            assert r.status_code == 200, r.text[:300]
        return sorted(out)[int(round(0.95 * len(out))) - 1]

    judged = gate.settle(f"areas.{name}", gate.median_of(once), budget, again=lambda: gate.median_of(once))
    print(f"areas.{name}: p95 {judged.first:.0f} ms (budget {budget})")
    assert judged.ok, str(judged)
