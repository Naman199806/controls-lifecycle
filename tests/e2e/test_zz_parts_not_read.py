"""Brief 383: parts made while nothing was read. SIMULATED plant, synthetic values, real Postgres.

The counter went from 41,480 to 41,520 in a gap from 16:00 to 16:12 UTC, inside the late shift: the shift's parts are
804, of which 40 while not read. A second gap lies across the change to the night shift: its 25 parts are in neither.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "tests" / "e2e", ROOT / "services" / "api" / "tests", ROOT):
    sys.path.insert(0, str(p))

from counted_once import (Upload, Value, connect, deliver, new_company, new_line, not_read,  # noqa: E402
                          ok, post, unread_rows, utc, worked_out)
from test_zz_one_downtime_number import engine  # noqa: E402,F401 - a fixture

START = utc(25, 13, 30)                  # the late shift begins (14:30 in Germany, winter time)
LATE_END = utc(25, 21)
END = utc(25, 23)
GAPS = ((utc(25, 16), utc(25, 16, 12)), (utc(25, 20, 50), utc(25, 21, 10)))


def v(ts, tag, value):
    return Value("Filler", tag, ts, value)


VALUES = (v(START, "State", 1), v(START, "Good", 40_716), v(START, "Reject", 10),
          v(utc(25, 15, 50), "Good", 41_480), v(utc(25, 16, 12), "Good", 41_520), v(utc(25, 16, 12), "Reject", 12),
          v(utc(25, 20, 40), "Good", 41_520), v(utc(25, 21, 10), "Good", 41_545), v(END, "Good", 41_545),
          v(END, "State", 1), v(END, "Reject", 12))


@pytest.fixture(scope="module")
def plant(engine):
    import api.db
    from api.routes import connections, kpi_check, kpis, shifts
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    clock = {"now": START}
    mp.setattr(api.db, "get_engine", lambda: engine)
    mp.setattr(connections, "_now", lambda: clock["now"])
    client, who = make_client(connections.router, kpi_check.router, kpis.router, shifts.router)
    client.app.dependency_overrides[kpi_check.get_now] = lambda: clock["now"]
    client.app.dependency_overrides[shifts.get_shift_llm] = lambda: None
    tid, uid = new_company(engine, client, who, clock)
    line_id, ids = new_line(engine, tid, uid)
    p = connect(engine, client, who, clock, tid, uid, line_id, ids, start=START, machines=("Filler",))
    deliver([(p, [Upload(VALUES, gaps=GAPS)])], start=START, end=END)
    yield engine, client, who, clock, p, ids
    mp.undo()


def test_the_parts_are_stored_for_what_they_are(plant):
    _engine, _client, _who, _clock, p, _ids = plant
    got = unread_rows(p, END)
    assert [(m, role, a, b, n, least) for m, role, a, b, n, least in got] == [
        ("Filler", "good", *GAPS[0], 40, False), ("Filler", "good", *GAPS[1], 25, False),
        ("Filler", "reject", *GAPS[0], 2, False)]
    hours = sum(r[3] for r in worked_out(p, END)[1])
    assert hours + 40 + 25 == 41_545 - 40_716               # nothing spread over hours, nothing lost


def test_the_kpi_page_has_them_beside_its_own_numbers(plant):
    _engine, client, _who, _clock, p, _ids = plant
    p.act()
    got = ok(client.get(f"/lines/{p.line_id}/kpis", params={"days": 1, "end": utc(26, 0).isoformat()}))
    day = got["current"]
    assert (day["inputs"]["good_count"], day["parts_not_read"]["good"], day["parts_not_read"]["reject"]) == (764, 65, 2)
    late = next(r for r in got["by_shift"] if r["key"] == "Late")
    assert (late["inputs"]["good_count"], late["parts_not_read"]["good"]) == (764, 40)
    assert [x["good"] for x in late["parts_not_read"]["across"]] == [25]
    (machine,) = got["by_machine"]
    assert machine["parts_not_read"]["good"] == 65
    # availability and performance are of the time read: the 804 are not in them
    assert day["inputs"]["total_count"] == 764 and late["inputs"]["total_count"] == 764


def test_does_it_add_up_is_even(plant):
    _engine, client, _who, _clock, p, ids = plant
    p.act()
    url = f"/lines/{p.line_id}/kpi-check/adds-up"
    got = ok(client.get(url, params={"machine_id": ids["Filler"], "shift_start": START.isoformat()}))
    assert (got["status"], got["parts"], got["parts_not_read"], got["difference"]) == ("adds_up", 764, 40, 804)


def test_the_shift_report_says_804_of_which_40(plant):
    _engine, client, _who, clock, p, _ids = plant
    p.act()
    got = ok(client.post(f"/lines/{p.line_id}/shift-reports", params={"now": clock["now"].isoformat()},
                         json={"start": START.isoformat()}))
    output = next(f["text"] for s in got["sections"] for f in s["facts"] if f["id"] == "output")
    assert output.startswith("Output 804 good units")
    assert "of which 40 while not read (16:00 to 16:12 UTC)" in output
    assert "25 more made while not read (20:50 to 21:10 UTC)" in output
    assert got["numbers"]["good"] == 764 and got["numbers"]["parts_not_read"]["good"] == 40


def test_a_gap_told_while_catching_up_reaches_the_reading_that_ends_it(plant):
    """The values come first, the gap after them, and the next counter reading is hours past the last gap: the hour of
    that reading is built again, so its parts are not left counted in it."""
    engine, client, who, clock, _p, _ids = plant
    tid, uid = new_company(engine, client, who, clock)
    line_id, ids = new_line(engine, tid, uid)
    p = connect(engine, client, who, clock, tid, uid, line_id, ids, start=START, machines=("Filler",))
    clock["now"] = utc(26, 6)
    values = (v(START, "State", 1), v(START, "Good", 40_716), v(utc(25, 15, 50), "Good", 41_480),
              v(utc(25, 20), "Good", 41_520))
    post(p, values, start=START, late=True, depth=50, waiting=utc(25, 20, 30))
    not_read(p, [GAPS[0]])
    assert [(r[1], r[2], r[3], r[4]) for r in unread_rows(p, END)] == [("good", GAPS[0][0], utc(25, 20), 40)]
    assert sum(r[3] for r in worked_out(p, END)[1]) == 41_520 - 40_716 - 40


def test_another_company_sees_none_of_it(plant):
    engine, client, who, clock, p, ids = plant
    new_company(engine, client, who, clock)
    from store import tenant_session
    from test_zz_one_downtime_number import company

    tid, uid = company(engine, "Sample other company")
    with tenant_session(engine, tid, uid) as s:
        assert s.conn.execute(text("select count(*) from parts_not_read")).scalar_one() == 0
    from v3_harness import principal

    who.current = principal(tenant=tid, user=uid, scopes=frozenset({"plant:read"}))
    assert client.get(f"/lines/{p.line_id}/kpis").status_code == 404
