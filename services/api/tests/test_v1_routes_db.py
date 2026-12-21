"""/v1 reads, assets and webhook management on a real Postgres (RLS): paging, UTC times, isolation, idempotent bulk."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from v1_support import (READ, WRITE, as_key, as_user, make_app, make_tenant, migrated_engine, seed_plant)

from api.routes.v1 import router


@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture
def env(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    a, b = make_tenant(engine, "V1 A"), make_tenant(engine, "V1 B")
    e = make_app(router)
    e.a, e.b, e.engine = a, b, engine
    as_user(e, *a)
    return e


def _sql(engine, sql, **p):
    with engine.begin() as conn:
        return conn.execute(text(sql), p)


def _page_all(client, url, **params):
    out, cursor = [], None
    for _ in range(50):
        r = client.get(url, params={**params, "limit": 2, **({"cursor": cursor} if cursor else {})})
        assert r.status_code == 200, r.text
        out += r.json()["items"]
        cursor = r.json()["next_cursor"]
        if not cursor:
            return out
    raise AssertionError("never ended")


def test_plants_lines_assets_page_and_isolate(env):
    c, (ta, _), (tb, _) = env.client, env.a, env.b
    for i in range(5):
        seed_plant(env.engine, ta, plant=f"P{i}", line=f"L{i}", machine=f"M{i}")
    seed_plant(env.engine, tb, plant="Other tenant")
    plants = _page_all(c, "/v1/plants")
    assert sorted(p["name"] for p in plants) == [f"P{i}" for i in range(5)]
    assert len({p["id"] for p in plants}) == 5                       # paging never repeats or skips a row
    assert len(_page_all(c, "/v1/lines")) == 5 and len(_page_all(c, "/v1/assets")) == 5
    lines = c.get("/v1/lines", params={"plant_id": plants[0]["id"]}).json()["items"]
    assert len(lines) == 1 and lines[0]["plant_id"] == plants[0]["id"]


def test_needs_the_read_scope_and_a_good_cursor(env):
    c = env.client
    as_user(env, *env.a, scopes=("ingest:write",))
    assert c.get("/v1/plants").status_code == 403
    as_key(env, *env.a, scopes=(READ,))
    assert c.get("/v1/plants").status_code == 200
    r = c.get("/v1/plants", params={"cursor": "not-a-cursor"})
    assert r.status_code == 400 and r.json()["error"]["code"] and "detail" in r.json()
    assert c.get("/v1/plants", params={"limit": 500}).status_code == 422
    assert c.get("/v1/stops", params={"from": "yesterday"}).status_code == 422


def test_stops_filter_window_and_utc_z(env):
    c = env.client
    ta = env.a[0]
    _, line, machine = seed_plant(env.engine, ta)
    t0 = datetime(2026, 3, 1, 6, 0, tzinfo=timezone.utc)
    for i in range(5):
        _sql(env.engine, "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                         "reason_text, planned) values (:t, :l, :m, :k, :a, :b, 'jam', :p)",
             t=ta, l=line, m=machine, k=str(uuid.uuid4()), a=t0 + timedelta(hours=i), b=t0 + timedelta(hours=i, minutes=7), p=i == 4)
    allstops = _page_all(c, "/v1/stops", line_id=line)
    assert [s["started_at"] for s in allstops] == sorted(s["started_at"] for s in allstops)
    assert allstops[0]["started_at"] == "2026-03-01T06:00:00Z" and allstops[0]["duration_seconds"] == 420
    win = c.get("/v1/stops", params={"from": "2026-03-01T07:00:00+00:00", "to": "2026-03-01T09:00:00Z"}).json()["items"]
    assert [s["started_at"] for s in win] == ["2026-03-01T07:00:00Z", "2026-03-01T08:00:00Z"]
    assert len(c.get("/v1/stops", params={"planned": True}).json()["items"]) == 1
    # an offset in the query is converted, not rejected
    off = c.get("/v1/stops", params={"from": "2026-03-01T09:00:00+02:00", "to": "2026-03-01T10:00:00+02:00"}).json()["items"]
    assert [s["started_at"] for s in off] == ["2026-03-01T07:00:00Z"]
    as_user(env, *env.b)
    assert c.get("/v1/stops").json()["items"] == []


def test_oee_work_orders_alarms_handovers_kpis(env):
    c = env.client
    ta, ua = env.a
    _, line, machine = seed_plant(env.engine, ta)
    s0 = datetime(2026, 3, 2, 6, 0, tzinfo=timezone.utc)
    for i in range(3):
        _sql(env.engine, "insert into shift_report (id, tenant_id, line_id, shift_name, shift_day, start_at, end_at, status, "
                         "sections, signed_name, signed_at) values (:i, :t, :l, 'Day', :d, :a, :b, :st, cast(:sec as jsonb), "
                         ":sn, :sa)",
             i=uuid.uuid4(), t=ta, l=line, d=(s0 + timedelta(days=i)).date(), a=s0 + timedelta(days=i), b=s0 + timedelta(days=i, hours=8),
             st="signed" if i else "draft", sec='{"numbers": {"oee": 0.%d1, "availability": 0.9, "performance": 0.8, "quality": 0.99}}' % (i + 5),
             sn="Pat Lead" if i else None, sa=(s0 + timedelta(days=i, hours=8)) if i else None)
    oee = _page_all(c, "/v1/oee", grain="shift", line_id=line)
    assert [o["oee"] for o in oee] == [0.51, 0.61, 0.71] and oee[0]["shift_name"] == "Day"
    assert oee[0]["period_start"] == "2026-03-02T06:00:00Z" and oee[0]["period_end"] == "2026-03-02T14:00:00Z"
    hand = _page_all(c, "/v1/handovers", line_id=line)
    assert [h["status"] for h in hand] == ["draft", "signed", "signed"]
    assert len(c.get("/v1/handovers", params={"status": "signed"}).json()["items"]) == 2
    assert hand[1]["signed_by_name"] == "Pat Lead" and hand[1]["signed_at"].endswith("Z")

    for i, v in enumerate((81.5, 83.0)):
        _sql(env.engine, "insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start, value, status, "
                         "coverage_pct) values (:t, 'oee', 'line', :o, 'day', :p, :v, 'live', 100)",
             t=ta, o=line, p=(s0 + timedelta(days=i)).date(), v=v)
    _sql(env.engine, "insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start, value, status, "
                     "coverage_pct) values (:t, 'availability', 'line', :o, 'day', :p, 90, 'live', 100)", t=ta, o=line, p=s0.date())
    days = _page_all(c, "/v1/oee", grain="day", line_id=line)
    assert [d["oee"] for d in days] == [81.5, 83.0] and days[0]["period_start"] == "2026-03-02T00:00:00Z"
    ks = _page_all(c, "/v1/kpis", owner_id=line)
    assert len(ks) == 3 and {k["kpi_key"] for k in ks} == {"oee", "availability"}     # same day+owner, two keys: none lost
    assert len(c.get("/v1/kpis", params={"kpi_key": "availability"}).json()["items"]) == 1

    _sql(env.engine, "insert into work_order (tenant_id, machine_id, description, opened_at, closed_at, wo_type, external_id) "
                     "values (:t, :m, 'replace belt', :o, :c, 'corrective', 'WO-1'), (:t, :m, 'lube', :o2, null, 'preventive', 'WO-2')",
         t=ta, m=machine, o=s0, c=s0 + timedelta(hours=2), o2=s0 + timedelta(days=1))
    wos = _page_all(c, "/v1/work-orders", machine_id=machine)
    assert [(w["external_id"], w["status"]) for w in wos] == [("WO-1", "closed"), ("WO-2", "open")]
    assert [w["external_id"] for w in c.get("/v1/work-orders", params={"status": "open"}).json()["items"]] == ["WO-2"]

    for i, k in enumerate(("raised", "acked", "cleared")):
        _sql(env.engine, "insert into alarm_event (id, tenant_id, machine_id, event_id, source, alarm_key, kind, ts, alarm_text) "
                         "values (:i, :t, :m, :e, 'csv', 'A1', :k, :ts, 'Guard open')",
             i=uuid.uuid4(), t=ta, m=machine, e=f"evt-{i}-{uuid.uuid4().hex[:6]}", k=k, ts=s0 + timedelta(minutes=i))
    al = _page_all(c, "/v1/alarms", machine_id=machine)
    assert [a["kind"] for a in al] == ["raised", "acked", "cleared"] and al[0]["text"] == "Guard open"
    assert [a["kind"] for a in c.get("/v1/alarms", params={"kind": "cleared"}).json()["items"]] == ["cleared"]

    as_user(env, *env.b)
    for url in ("/v1/oee", "/v1/handovers", "/v1/kpis", "/v1/work-orders", "/v1/alarms"):
        assert c.get(url).json()["items"] == [], url


def test_assets_create_patch_and_external_id_rules(env):
    c = env.client
    ta, _ = env.a
    _, line, _m = seed_plant(env.engine, ta)
    body = {"line_id": line, "name": "Filler 3", "external_id": "ERP-1001", "external_system": "sap_pm",
            "manufacturer": "Siemens", "category": "packaging", "criticality": 4}
    r = c.post("/v1/assets", json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["external_id"] == "ERP-1001" and a["external_system"] == "sap_pm" and a["manufacturer"] == "Siemens"
    assert c.post("/v1/assets", json=body).status_code == 409
    assert c.post("/v1/assets", json={**body, "external_system": "maximo"}).status_code == 201   # another system, other id space
    found = c.get("/v1/assets", params={"external_id": "ERP-1001", "external_system": "sap_pm"}).json()["items"]
    assert [x["id"] for x in found] == [a["id"]]
    p = c.patch(f"/v1/assets/{a['id']}", json={"location": "Hall 2", "criticality": None, "model": "S7"})
    assert p.status_code == 200 and p.json()["location"] == "Hall 2" and p.json()["criticality"] is None
    assert p.json()["name"] == "Filler 3" and p.json()["manufacturer"] == "Siemens"          # untouched fields stay
    assert c.patch(f"/v1/assets/{a['id']}", json={"name": None}).status_code == 422
    assert c.patch(f"/v1/assets/{a['id']}", json={"category": "toaster"}).status_code == 422
    other = c.post("/v1/assets", json={"line_id": line, "name": "X", "external_id": "ERP-2", "external_system": "sap_pm"}).json()
    assert c.patch(f"/v1/assets/{other['id']}", json={"external_id": "ERP-1001"}).status_code == 409
    assert c.patch(f"/v1/assets/{uuid.uuid4()}", json={"name": "x"}).status_code == 404
    assert c.post("/v1/assets", json={**body, "external_id": "N", "line_id": str(uuid.uuid4())}).status_code == 404


def test_assets_are_tenant_private(env):
    c = env.client
    ta, tb = env.a[0], env.b[0]
    _, line_a, _m = seed_plant(env.engine, ta)
    mine = c.post("/v1/assets", json={"line_id": line_a, "name": "Mine", "external_id": "E1"}).json()
    as_user(env, *env.b)
    assert c.post("/v1/assets", json={"line_id": line_a, "name": "Steal", "external_id": "E1"}).status_code == 404
    assert c.patch(f"/v1/assets/{mine['id']}", json={"name": "pwned"}).status_code == 404
    assert c.get("/v1/assets").json()["items"] == []
    _, line_b, _m = seed_plant(env.engine, tb)
    assert c.post("/v1/assets", json={"line_id": line_b, "name": "Own", "external_id": "E1"}).status_code == 201   # same id, own tenant


def test_writes_need_the_write_scope(env):
    as_key(env, *env.a, scopes=(READ,))
    _, line, _m = seed_plant(env.engine, env.a[0])
    assert env.client.post("/v1/assets", json={"line_id": line, "name": "x"}).status_code == 403
    assert env.client.post("/v1/assets/bulk", json={"items": [{"external_id": "1", "line_id": line, "name": "x"}]}).status_code == 403
    as_key(env, *env.a, scopes=(READ, WRITE))
    assert env.client.post("/v1/assets", json={"line_id": line, "name": "x"}).status_code == 201


def test_bulk_upsert_is_idempotent_on_external_id(env):
    c = env.client
    _, line, _m = seed_plant(env.engine, env.a[0])
    items = [{"external_id": f"ERP-{i}", "external_system": "fiix", "line_id": line, "name": f"Asset {i}",
              "manufacturer": "Rockwell Automation", "location": "Hall 1"} for i in range(3)]
    r1 = c.post("/v1/assets/bulk", json={"items": items})
    assert r1.status_code == 200, r1.text
    assert (r1.json()["created"], r1.json()["updated"], r1.json()["unchanged"]) == (3, 0, 0)
    ids = [i["id"] for i in r1.json()["items"]]
    r2 = c.post("/v1/assets/bulk", json={"items": items})
    assert (r2.json()["created"], r2.json()["updated"], r2.json()["unchanged"]) == (0, 0, 3)
    assert [i["id"] for i in r2.json()["items"]] == ids                       # same machines, not copies
    assert len(c.get("/v1/assets", params={"external_system": "fiix"}).json()["items"]) == 3
    items[1] = {"external_id": "ERP-1", "external_system": "fiix", "name": "Asset 1 renamed"}   # no line_id needed to update
    r3 = c.post("/v1/assets/bulk", json={"items": items[:2]})
    assert (r3.json()["created"], r3.json()["updated"], r3.json()["unchanged"]) == (0, 1, 1)
    got = c.get("/v1/assets", params={"external_id": "ERP-1"}).json()["items"][0]
    assert got["name"] == "Asset 1 renamed" and got["location"] == "Hall 1"      # fields not sent are kept


def test_bulk_is_all_or_nothing_and_checked(env):
    c = env.client
    _, line, _m = seed_plant(env.engine, env.a[0])
    ok = {"external_id": "A", "line_id": line, "name": "A"}
    bad_new = {"external_id": "B", "name": "no line"}
    r = c.post("/v1/assets/bulk", json={"items": [ok, bad_new]})
    assert r.status_code == 422 and "items[1]" in r.json()["detail"]
    assert c.get("/v1/assets", params={"external_id": "A"}).json()["items"] == []           # nothing was kept
    assert c.post("/v1/assets/bulk", json={"items": [ok, ok]}).status_code == 422             # duplicate in one request
    assert c.post("/v1/assets/bulk", json={"items": []}).status_code == 422
    assert c.post("/v1/assets/bulk", json={"items": [{**ok, "external_id": str(i)} for i in range(501)]}).status_code == 422
    assert c.post("/v1/assets/bulk", json={"items": [{**ok, "category": "toaster"}]}).status_code == 422
