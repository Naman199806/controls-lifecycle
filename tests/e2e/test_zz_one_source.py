"""E2E (brief 373): one day held in both sources, read by every screen.

A line has a live connection's stops and counts of a day and the plant's own export of the same day, with stops at
other times (so counting twice cannot hide behind the once-per-machine rule). Every screen counts the live ones only.
The export check still reads the export alone; a person can choose the export and undo it; a before number stays when
live history arrives later; another company gets nothing.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). Synthetic data, no network, no LLM.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import text

from tests.e2e.test_zz_one_downtime_number import (DAY, LOG_MINUTES, LOG_STOPS, NOW, SCOPES, STOPS, client, company,  # noqa: F401
                                                   engine, ok, rest, screens, seed)

LIVE_GOOD, EXPORT_GOOD = 400, 500


def at(hhmm: str, shift_hours: int = 0) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return NOW.replace(hour=h, minute=m) + timedelta(hours=shift_hours)


def live_day(engine, tid: str, line, *, days_back: int = 0, set_up: datetime | None = None) -> None:
    """What a connection wrote for DAY: the reading stretch, the three stops and one period of counts."""
    cid = uuid.uuid4()
    back = timedelta(days=days_back)
    with engine.begin() as conn:
        machines = {r.name: r.id for r in conn.execute(text("select id, name from machine where line_id = :l"),
                                                       {"l": line.id})}
        common = {"t": tid, "l": line.id, "c": cid}
        conn.execute(text("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, created_at) "
                          "values (:c, :t, :l, 'opcua', 'Sample PLC', 'on', :at)"),
                     {**common, "at": set_up or NOW - timedelta(days=60)})
        conn.execute(text("insert into connection_reading (tenant_id, connection_id, stretch_id, started_at, until_at) "
                          "values (:t, :c, :s, :a, :b)"),
                     {**common, "s": uuid.uuid4(), "a": at("06:00") - back, "b": NOW - back})
        for a, b, machine, reason in STOPS:
            conn.execute(text(
                "insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                "reason_code, reason_text, source, connection_id) values (:i, :t, :l, :m, :k, :a, :b, :r, :r, "
                "'connection', :c)"), {**common, "i": uuid.uuid4(), "m": machines[machine], "k": str(uuid.uuid4()),
                                       "a": at(a) - back, "b": at(b) - back, "r": reason})
        conn.execute(text(
            "insert into production_run (id, tenant_id, line_id, natural_key, started_at, ended_at, good_count, "
            "ideal_cycle_seconds, connection_id) values (:i, :t, :l, :k, :a, :b, :g, 30, :c)"),
            {**common, "i": uuid.uuid4(), "k": str(uuid.uuid4()), "a": at("06:00") - back, "b": at("14:00") - back,
             "g": LIVE_GOOD})


def export_day(c, line, *, days_back: int = 0) -> None:
    """The plant's export of the same day: the same stops two hours later, and more parts."""
    day = DAY - timedelta(days=days_back)
    stops = "\n".join(f"{day} {at(a, 2):%H:%M},{day} {at(b, 2):%H:%M},{m},{line.name},{r},{r} stop,Unplanned"
                      for a, b, m, r in STOPS)
    log = "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n" + stops + "\n"
    ok(c.post("/kpis/import", files={"file": (f"stops-{day}.csv", log.encode(), "text/csv")}))
    counts = ("Start Time,End Time,Line,Good Count,Scrap Count,Ideal Cycle Time (s)\n"
              f"{day} 06:00,{day} 14:00,{line.name},{EXPORT_GOOD},0,30\n")
    ok(c.post("/kpis/import", files={"file": (f"counts-{day}.csv", counts.encode(), "text/csv")}))


def good_parts(c, line) -> int:
    return ok(c.get(f"/lines/{line.id}/kpis", params={"end": NOW.isoformat()}))["current"]["inputs"]["good_count"]


def test_one_day_in_both_sources_counts_once_everywhere(engine, client):
    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "Both sources")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES | {"admin"})
    plant, line, _ = seed(engine, tid, uid)
    live_day(engine, tid, line)
    export_day(c, line)

    seen = screens(c, plant, line)
    seen.update(rest(c, who, engine, tid, plant, line))
    assert seen == {name: LOG_MINUTES for name in seen}
    assert good_parts(c, line) == LIVE_GOOD
    week = ok(c.get(f"/lines/{line.id}/kpis", params={"end": NOW.isoformat()}))["downtime"]
    assert (week["source"], week["stops"]) == ("stop_log", LOG_STOPS)


def test_the_export_check_reads_the_export_alone(engine, client):
    from api.routes import kpi_check

    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "Export check")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _, line, _ = seed(engine, tid, uid)
    live_day(engine, tid, line)
    export_day(c, line)
    from store import kpis, tenant_session

    with tenant_session(engine, tid, uid) as s:
        start, end = at("00:00"), NOW
        _, got = kpi_check.check_line(kpis.runs_for_line(s, line.id, start, end, export_only=True),
                                      kpis.events_for_line(s, line.id, start, end, export_only=True))
    assert [p.inputs.good_count for p in got.periods] == [EXPORT_GOOD]
    assert got.periods[0].stops_logged == LOG_STOPS


def test_a_before_number_stays_when_live_history_arrives(engine, client):
    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "Before")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _, line, _ = seed(engine, tid, uid)
    export_day(c, line, days_back=10)
    pilot = ok(c.post(f"/lines/{line.id}/pilot", json={"start_date": str(DAY - timedelta(days=5))}))
    before = pilot["baseline"]
    live_day(engine, tid, line, days_back=10, set_up=NOW - timedelta(days=1))    # fetched afterwards
    again = ok(c.post(f"/pilots/{pilot['id']}/baseline"))["baseline"]
    assert before["downtime_hours"] and again == before


def test_the_page_says_the_source_and_a_person_can_choose_the_export(engine, client):
    from api.routes import one_source
    from v3_harness import make_client, principal

    c, who = client
    tid, uid = company(engine, "Choice")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _, line, _ = seed(engine, tid, uid)
    live_day(engine, tid, line)
    export_day(c, line)
    sc, me = make_client(one_source.router)
    me.current = who.current
    url = f"/lines/{line.id}/data-source"
    window = {"from": at("00:00").isoformat(), "to": NOW.isoformat()}

    got = ok(sc.get(url, params=window))
    assert (got["source"], got["export_present"]) == ("live", True)
    body = {"from": at("06:00").isoformat(), "to": NOW.isoformat(), "reason": "Counter was being replaced",
            "name": "Sample Lead"}
    chosen = ok(sc.post(f"{url}/choices", json=body))
    assert chosen["source"] == "export" and chosen["stretches"][0]["chosen"]
    assert good_parts(c, line) == EXPORT_GOOD
    ok(sc.post(f"{url}/choices/{chosen['choices'][0]['id']}/undo", json={"name": "Sample Lead"}))
    assert good_parts(c, line) == LIVE_GOOD
    kept = ok(sc.get(url, params=window))["choices"][0]
    assert (kept["name"], kept["undone_by"]) == ("Sample Lead", "Sample Lead")

    other, stranger = company(engine, "Someone else")
    me.current = principal(tenant=other, user=stranger, scopes=SCOPES)
    assert sc.get(url, params=window).status_code == 404
    assert sc.post(f"{url}/choices", json=body).status_code == 404
