"""GET /lines/{id}/live (brief 86) on the in-memory store, with a stand-in for brief 85's store.live.

The router is mounted on a local app; registering it in api.main is an integration note for the lead.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

import store
from api.routes import live as live_routes
from live_read_fake import install_fake_live
from process_fake import install_fake_process
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
DAY = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)


def iso(d: datetime) -> str:
    return d.isoformat().replace("+00:00", "Z")


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    process = install_fake_process(monkeypatch, db)
    live = install_fake_live(monkeypatch, db, process)
    monkeypatch.setattr(live_routes, "_now", lambda: NOW)
    client, who = make_client(live_routes.router)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    p = store.plants.create(s, "Plant")
    ln = store.lines.create(s, p.id, "Bottling line 1")
    filler = store.machines.create(s, ln.id, "Filler")
    capper = store.machines.create(s, ln.id, "Capper")
    labeler = store.machines.create(s, ln.id, "Labeler")
    quiet = store.machines.create(s, ln.id, "Case packer")
    return client, who, live, s, {"line": ln.id, "filler": filler.id, "capper": capper.id, "labeler": labeler.id,
                                  "quiet": quiet.id}


def ev(state, ts, code=None, text=None):
    return {"kind": "state", "state": state, "ts": iso(ts), "reason_code": code, "reason_text": text}


def seed(live, s, ids):
    # Filler: ran from 06:00, jammed 10:00-10:30, faulted again at 11:45 (still faulted at 12:00)
    live.record_events(s, "mqtt", ids["filler"], [
        ev("running", DAY + timedelta(hours=6)), ev("stopped", DAY + timedelta(hours=10), "JAM", "Bottle jam"),
        ev("running", DAY + timedelta(hours=10, minutes=30)),
        ev("faulted", DAY + timedelta(hours=11, minutes=45), "E104", "Drive overload")])
    live.record_samples(s, "mqtt", ids["filler"], [
        {"tag": "Filler temperature", "ts": iso(NOW - timedelta(seconds=10 * (40 - i))), "value": 20 + i * 0.1,
         "unit": "degC"} for i in range(40)])
    # Capper: running since yesterday 23:00 (an open-before-today stop is clipped to today)
    live.record_events(s, "opcua", ids["capper"], [
        ev("stopped", DAY - timedelta(hours=2), "CHANGEOVER"), ev("running", DAY + timedelta(hours=1))])
    live.record_samples(s, "opcua", ids["capper"], [
        {"tag": "Torque", "ts": iso(NOW - timedelta(seconds=30)), "value": 2.5, "unit": "Nm"}])
    # Labeler: idle, last heard from long ago (stale)
    live.record_events(s, "mqtt", ids["labeler"], [ev("idle", DAY + timedelta(hours=7))])


def machines(body):
    return {m["name"]: m for m in body["machines"]}


def test_line_live_status(env):
    client, _, live, s, ids = env
    seed(live, s, ids)
    r = client.get(f"/lines/{ids['line']}/live")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["line"]["name"] == "Bottling line 1" and b["refresh_seconds"] == 10 and b["live_connected"]
    assert b["as_of"].startswith("2026-12-07T12:00:00") and b["day_start"].startswith("2026-12-07T00:00:00")
    assert b["counts"] == {"running": 1, "stopped": 0, "faulted": 1, "idle": 1, "unknown": 1}
    ms = machines(b)

    f = ms["Filler"]
    assert (f["state"], f["state_label"], f["reason_code"], f["reason_text"]) == \
        ("faulted", "Faulted", "E104", "Drive overload")
    assert f["since"].startswith("2026-12-07T11:45:00") and f["duration_seconds"] == 15 * 60
    assert f["source"] == "mqtt" and f["href"] == f"/machines/{ids['filler']}" and not f["stale"]
    # today 00:00-12:00 = 720 min; down 30 (jam) + 15 (open fault) = 45 min -> 93.75 % not stopped
    assert f["downtime_minutes_today"] == 45.0 and f["stops_today"] == 2
    assert f["running_pct_today"] == pytest.approx(675 / 720)
    (p,) = f["parameters"]
    assert (p["name"], p["unit"]) == ("Filler temperature", "degC")
    assert len(p["values"]) == 30 and p["values"][-1]["value"] == pytest.approx(23.9)
    assert p["last_value"] == pytest.approx(23.9)

    c = ms["Capper"]
    assert c["state"] == "running" and c["reason_code"] is None and c["source"] == "opcua"
    assert c["downtime_minutes_today"] == 60.0 and c["stops_today"] == 1   # 22:00 stop clipped to 00:00-01:00

    lab = ms["Labeler"]
    assert lab["state"] == "idle" and lab["stale"] and lab["state_label"] == "Idle"

    q = ms["Case packer"]
    assert (q["state"], q["state_label"], q["running_pct_today"], q["parameters"]) == \
        ("unknown", "No live data", None, [])


def test_parameters_capped_and_newest_first(env):
    client, _, live, s, ids = env
    for i in range(6):
        live.record_samples(s, "mqtt", ids["filler"], [
            {"tag": f"P{i}", "ts": iso(NOW - timedelta(minutes=10 - i)), "value": float(i), "unit": None}])
    b = client.get(f"/lines/{ids['line']}/live", params={"params": 3}).json()
    assert [p["name"] for p in machines(b)["Filler"]["parameters"]] == ["P5", "P4", "P3"]
    assert client.get(f"/lines/{ids['line']}/live", params={"params": 9}).status_code == 422


def test_day_start_override_and_limits(env):
    client, _, live, s, ids = env
    seed(live, s, ids)
    b = client.get(f"/lines/{ids['line']}/live", params={"day_start": "2026-12-07T10:00:00+00:00"}).json()
    f = machines(b)["Filler"]
    assert f["downtime_minutes_today"] == 45.0 and f["running_pct_today"] == pytest.approx(75 / 120)
    assert client.get(f"/lines/{ids['line']}/live", params={"day_start": "2026-12-01T00:00:00Z"}).status_code == 422
    assert client.get(f"/lines/{ids['line']}/live", params={"day_start": "2026-12-08T00:00:00Z"}).status_code == 422
    assert client.get(f"/lines/{ids['line']}/live", params={"day_start": "yesterday"}).status_code == 422


def test_other_tenant_gets_404(env):
    client, who, live, s, ids = env
    seed(live, s, ids)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    r = client.get(f"/lines/{ids['line']}/live")
    assert r.status_code == 404
    assert client.get(f"/lines/{uuid4()}/live").status_code == 404


def test_needs_plant_read(env):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(live_routes.router)

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=frozenset({"ingest:write", "plant:write"}))
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    r = TestClient(app, raise_server_exceptions=False).get(f"/lines/{env[4]['line']}/live")
    assert r.status_code == 403, r.text


def test_without_live_store_shows_unknown(env, monkeypatch):
    client, _, live, s, ids = env
    seed(live, s, ids)
    monkeypatch.delattr(store, "live")
    b = client.get(f"/lines/{ids['line']}/live").json()
    assert not b["live_connected"] and b["counts"]["unknown"] == 4
    # samples still come from process_params
    assert machines(b)["Filler"]["parameters"][0]["name"] == "Filler temperature"


def test_route_is_read_only():
    methods = {m for r in live_routes.router.routes for m in r.methods}
    assert methods == {"GET"}


def test_downtime_union_clips_and_merges_overlaps():
    h = lambda x: DAY + timedelta(hours=x)  # noqa: E731
    mins, n = live_routes.downtime_minutes([(h(-1), h(1)), (h(2), h(4)), (h(3), h(5)), (h(11), None)], DAY, h(12))
    assert (mins, n) == (60 + 180 + 60, 4)
    assert live_routes.downtime_minutes([(h(13), None)], DAY, h(12)) == (0.0, 0)
