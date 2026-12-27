"""E2E (brief 211): stops come in from a collector, an operator gives reasons at the machine, splits one stop and merges two
short ones, and the coverage number follows. Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL;
one fresh database per module). A second tenant sees none of it.

The original stop (downtime_event) is never changed. Read-only toward plant systems.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
RW = frozenset({"plant:read", "plant:write"})
PHOTO = "floor-photo-" + "b" * 32 + ".png"


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.stop_reason')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0211_stop_reasons.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_reasons_split_merge_and_coverage_on_postgres(engine, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import stop_reasons as routes

    new = lambda: str(uuid.uuid4())  # noqa: E731
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ids = {k: new() for k in ("ta", "tb", "ua", "ub", "plant", "line", "m1", "m2")}
    stops = {k: new() for k in ("long", "a", "b", "fault1", "fault2", "planned", "running")}
    at = lambda mins: now - timedelta(minutes=mins)  # noqa: E731
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t, u, n in (("ta", "ua", "A"), ("tb", "ub", "B")):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"E2E stops {n}")
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[t], u=ids[u])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Plant')", p=ids["plant"], t=ids["ta"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 1')", l=ids["line"], t=ids["ta"], p=ids["plant"])
        for m in ("m1", "m2"):
            x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, :n, 3)", m=ids[m], t=ids["ta"], l=ids["line"], n=f"Machine {m}")
        # (key, machine, start min ago, minutes, fault, planned, open)
        for key, m, ago, dur, fault, planned, is_open in (
            ("long", "m1", 300, 30, None, False, False), ("a", "m1", 200, 3, None, False, False), ("b", "m1", 190, 4, None, False, False),
            ("fault1", "m2", 120, 5, "F7", False, False), ("fault2", "m2", 100, 5, "f7", False, False),
            ("planned", "m1", 60, 20, None, True, False), ("running", "m1", 5, 0, None, False, True),
        ):
            x("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned, is_open, source, live_state) "
              "values (:i, :t, :l, :m, :k, :s, :e, :f, :p, :o, :src, :ls)", i=stops[key], t=ids["ta"], l=ids["line"], m=ids[m], k=f"e2e-{key}-{ids['ta']}",
              s=at(ago), e=at(ago - dur), f=fault, p=planned, o=is_open, src="opcua" if is_open else "file", ls="stopped" if is_open else None)

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    cl, who = make_client(routes.router)
    cl.raise_server_exceptions = True
    who.current = principal(tenant=ids["ta"], user=ids["ua"], scopes=RW)
    queue = lambda m="m1": cl.get(f"/machines/{ids[m]}/stop-reasons/queue").json()  # noqa: E731
    give = lambda *items: cl.post("/stop-reasons/sync", json={"items": list(items)}).json()["results"]  # noqa: E731
    it = lambda stop, reason="jam_infeed", **kw: {"client_id": new(), "stop_id": stops[stop], "reason_id": reason, **kw}  # noqa: E731

    # 1. The queue: unplanned stops with no reason, newest first; the planned stop is not asked about; a running stop is listed.
    q = queue()
    assert "stops" in q, q
    assert [s["stop_id"] for s in q["stops"]] == [stops["running"], stops["b"], stops["a"], stops["long"]]
    assert q["stops"][0]["running"] and q["stops"][0]["ask_now"] is False
    long = next(s for s in q["stops"] if s["stop_id"] == stops["long"])
    assert long["minutes"] == 30 and long["ask_now"] is True and q["sample_tree"] is True and len(q["tiles"]) == 6

    # 2. Two taps: the long stop gets a reason with a note and a photo; a retry of the same entry stores once.
    one = it("long", note="belt slipped", photo_ref=PHOTO)
    assert give(one)[0]["status"] == "saved" and give(one)[0]["status"] == "duplicate"
    assert stops["long"] not in [s["stop_id"] for s in queue()["stops"]]
    h = cl.get(f"/stops/{stops['long']}/reasons").json()
    assert "reasons" in h, h
    assert h["reasons"][0]["note"] == "belt slipped" and h["reasons"][0]["photo_ref"] == PHOTO and h["reasons"][0]["in_force"] is True

    # 3. A reason can be changed: both stay in the history, the newest is in force.
    give(it("long", "motor_trip"))
    h = cl.get(f"/stops/{stops['long']}/reasons").json()
    assert "reasons" in h, h
    assert [(r["reason_id"], r["in_force"]) for r in h["reasons"]] == [("motor_trip", True), ("jam_infeed", False)]

    # 4. Same fault on the same machine within an hour: the reason just given is suggested (fixed rule, saved nothing).
    assert give(it("fault1", "no_product"))[0]["status"] == "saved"
    s2 = [s for s in queue("m2")["stops"] if s["stop_id"] == stops["fault2"]][0]
    assert s2["suggestion"]["rule"] == "same_as_last_stop" and s2["suggestion"]["text"] == "Suggested: Waiting for product (fault F7)"

    # 5. Merge two short stops of one machine under one reason; a retry adds nothing.
    body = {"client_id": "merge-e2e-1", "stop_ids": [stops["a"], stops["b"]], "reason_id": "label_empty", "note": "same roll"}
    m = cl.post("/stop-reasons/merge", json=body).json()
    assert m["duplicate"] is False and cl.post("/stop-reasons/merge", json=body).json() == {**m, "duplicate": True}
    with engine.begin() as c:
        got = c.execute(text("select count(*), count(distinct merge_group) from stop_reason where stop_id in (:a, :b)"), {"a": stops["a"], "b": stops["b"]}).one()
    assert tuple(got) == (2, 1)

    # 6. Split the long stop: two parts; the first keeps its reason, the second is asked about on its own.
    cut = at(300 - 12)
    assert cl.post(f"/stops/{stops['long']}/split", json={"split_at": cut.isoformat()}).status_code == 201
    parts = [s for s in queue()["stops"] if s["stop_id"] == stops["long"]]
    assert [(p["segment"], p["minutes"]) for p in parts] == [(1, 18.0)]
    assert give(it("long", "changeover", segment=1))[0]["status"] == "saved"
    with engine.begin() as c:
        orig = c.execute(text("select started_at, ended_at from downtime_event where id = :i"), {"i": stops["long"]}).one()
    assert orig.ended_at - orig.started_at == timedelta(minutes=30), "the original stop is never changed"

    # 7. Coverage: unplanned finished minutes with a reason / all unplanned finished minutes (the running and planned stops do not count).
    cov = cl.get(f"/lines/{ids['line']}/stop-reasons/coverage?days=1").json()
    # brief 364: the total is the stop log's, so the stop running for 5 minutes is in it; the share is of finished stops
    assert (cov["downtime_minutes"], cov["running_minutes"]) == (30 + 3 + 4 + 5 + 5 + 5, 5) and cov["with_reason_minutes"] == 30 + 3 + 4 + 5 and cov["pct"] == round(100 * 42 / 47, 1)
    give(it("fault2", "no_product"))
    assert cl.get(f"/lines/{ids['line']}/stop-reasons/coverage?days=1").json()["pct"] == 100.0

    # 8. Another tenant sees none of it and cannot touch it.
    who.current = principal(tenant=ids["tb"], user=ids["ub"], scopes=RW)
    assert cl.get(f"/machines/{ids['m1']}/stop-reasons/queue").status_code == 404
    assert cl.get(f"/stops/{stops['long']}/reasons").status_code == 404
    assert give(it("long", "jam_infeed"))[0]["status"] == "rejected"
    assert cl.post(f"/stops/{stops['long']}/split", json={"split_at": cut.isoformat()}).status_code == 404
