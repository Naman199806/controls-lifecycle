"""/connections routes (brief 113) on the in-memory store: wizard steps, collector uploads, KPIs, health,
automation, tenant isolation and scopes. The router is mounted on a local app (registering it in api.main is an
integration note). The real store is covered by tests/test_connections_db.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

import store
from api.routes import connections as routes
from api.routes import kpis as kpi_routes
from connections_fake import install_fake_connections
from kpis_fake import FakeRiskScores
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def t(h, m=0, s=0):
    return datetime(2026, 12, 1, h, m, s, tzinfo=timezone.utc)


def iso(d):
    return d.isoformat().replace("+00:00", "Z")


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    conns, kpis, incidents = install_fake_connections(monkeypatch, db)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    client, who = make_client(routes.router, kpi_routes.router)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    p = store.plants.create(s, "Plant")
    ln = store.lines.create(s, p.id, "Bottling line 1")
    filler = store.machines.create(s, ln.id, "Filler 3")
    capper = store.machines.create(s, ln.id, "Capper")
    return client, who, conns, kpis, incidents, {"line": ln.id, "filler": filler.id, "capper": capper.id}


def make_conn(c, ids, kind="opcua"):
    r = c.post("/connections", json={"line_id": str(ids["line"]), "kind": kind, "endpoint_label": "Line 1 KepServer"})
    assert r.status_code == 201, r.text
    return r.json()


BROWSE = [{"address": "ns=2;s=Filler3.State", "name": "Line1/Filler3/State"},
          {"address": "ns=2;s=Filler3.Good", "name": "Line1/Filler3/GoodCount"},
          {"address": "ns=2;s=Filler3.Reject", "name": "Line1/Filler3/RejectCount"},
          {"address": "ns=2;s=Filler3.Fault", "name": "Line1/Filler3/FaultCode"},
          {"address": "ns=2;s=Capper.Running", "name": "Line1/Capper/Running"},
          {"address": "ns=2;s=Ambient", "name": "Line1/Ambient/Temp"}]


def mapping(ids):
    f = str(ids["filler"])
    return {"items": [
        {"address": "ns=2;s=Filler3.State", "machine_id": f, "role": "run_state",
         "params": {"running": [1], "stopped": [0], "faulted": [3], "idle": [2]}},
        {"address": "ns=2;s=Filler3.Good", "machine_id": f, "role": "good_count", "params": {"ideal_cycle_seconds": 2}},
        {"address": "ns=2;s=Filler3.Reject", "machine_id": f, "role": "reject_count", "params": {}},
        {"address": "ns=2;s=Filler3.Fault", "machine_id": f, "role": "fault_code",
         "params": {"reasons": {"F12": "Jam at infeed"}, "planned_codes": ["CO"]}}]}


# The hand-worked two hours from packages/rules/tests/test_signals.py, as raw collector values.
SIGNALS = [("ns=2;s=Filler3.State", t(6), 1), ("ns=2;s=Filler3.Good", t(6), 1000), ("ns=2;s=Filler3.Reject", t(6), 50),
           ("ns=2;s=Filler3.Fault", t(6, 29, 59), "F12"), ("ns=2;s=Filler3.State", t(6, 30), 3),
           ("ns=2;s=Filler3.Fault", t(6, 40), ""), ("ns=2;s=Filler3.State", t(6, 40), 1),
           ("ns=2;s=Filler3.Good", t(7), 1700), ("ns=2;s=Filler3.Reject", t(7), 60),
           ("ns=2;s=Filler3.Fault", t(7, 9, 59), "CO"), ("ns=2;s=Filler3.State", t(7, 10), 0),
           ("ns=2;s=Filler3.Fault", t(7, 30), ""), ("ns=2;s=Filler3.State", t(7, 30), 1),
           ("ns=2;s=Filler3.Good", t(7, 59, 59), 2300), ("ns=2;s=Filler3.Reject", t(7, 59, 59), 60),
           ("ns=2;s=Ambient", t(7), 21.5)]


def upload(c, cid, items=SIGNALS, sent_at=NOW):
    r = c.post(f"/connections/{cid}/collector/signals", json={
        "items": [{"address": a, "ts": iso(ts), "value": v} for a, ts, v in items], "sent_at": iso(sent_at)})
    assert r.status_code == 200, r.text
    return r.json()


def wizard_to_mapped(c, ids):
    conn = make_conn(c, ids)
    cid = conn["id"]
    assert c.post(f"/connections/{cid}/collector/browse", json={"ok": True, "items": BROWSE}).status_code == 200
    r = c.put(f"/connections/{cid}/map", json=mapping(ids))
    assert r.status_code == 200, r.text
    return cid


# ---- create / list / get ------------------------------------------------------------------------

def test_create_list_get_and_collector_config_without_secrets(env):
    c, _who, _conns, _kpis, _inc, ids = env
    conn = make_conn(c, ids)
    assert conn["status"] == "draft" and conn["line_name"] == "Bottling line 1" and conn["mapped"] == 0
    assert conn["automation"] == {"open_incident_on_fault": False}
    assert f'connection_id = "{conn["id"]}"' in conn["collector_config"]
    assert "password_env" in conn["collector_config"] and "password =" not in conn["collector_config"]
    assert [x["id"] for x in c.get("/connections", params={"line_id": str(ids["line"])}).json()["items"]] == [conn["id"]]
    assert c.get(f"/connections/{conn['id']}").json()["endpoint_label"] == "Line 1 KepServer"


def test_endpoint_label_with_a_secret_is_refused(env):
    c, *_rest, ids = env
    r = c.post("/connections", json={"line_id": str(ids["line"]), "kind": "opcua",
                                     "endpoint_label": "opc.tcp://admin:hunter2@10.0.0.5:4840"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "STORE_INVALID_INPUT"
    r = c.post("/connections", json={"line_id": str(ids["line"]), "kind": "modbus_write", "endpoint_label": "x"})
    assert r.status_code == 422


# ---- test connection, browse, suggestions, map ----------------------------------------------------

def test_browse_suggests_roles_and_machines(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = make_conn(c, ids)["id"]
    r = c.post(f"/connections/{cid}/collector/browse", json={"ok": False, "error": "BadIdentityTokenRejected"})
    assert r.status_code == 200 and c.get(f"/connections/{cid}").json()["status"] == "draft"
    c.post(f"/connections/{cid}/collector/browse", json={"ok": True, "items": BROWSE})
    assert c.get(f"/connections/{cid}").json()["status"] == "tested"
    b = c.get(f"/connections/{cid}/browse").json()
    assert len(b["items"]) == 6
    sug = {s["address"]: (s["role"], s["machine_name"]) for s in b["suggestions"]}
    assert sug["ns=2;s=Filler3.State"] == ("run_state", "Filler 3")
    assert sug["ns=2;s=Filler3.Good"] == ("good_count", "Filler 3")
    assert sug["ns=2;s=Capper.Running"] == ("run_state", "Capper")
    assert "ns=2;s=Ambient" not in sug
    assert all(s["confirmed"] is False for s in b["suggestions"])
    kinds = [e["kind"] for e in c.get(f"/connections/{cid}/events").json()["items"]]
    assert kinds[:2] == ["tested", "test_failed"]


def test_map_save_and_collector_reads_it(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    got = c.get(f"/connections/{cid}/map").json()["items"]
    assert [(i["address"], i["role"], i["machine_name"]) for i in got][:2] == [
        ("ns=2;s=Filler3.Fault", "fault_code", "Filler 3"), ("ns=2;s=Filler3.Good", "good_count", "Filler 3")]
    cm = c.get(f"/connections/{cid}/collector/map").json()
    assert cm["status"] == "mapped" and {i["address"] for i in cm["items"]} == {
        "ns=2;s=Filler3.State", "ns=2;s=Filler3.Good", "ns=2;s=Filler3.Reject", "ns=2;s=Filler3.Fault"}
    bad = mapping(ids)
    bad["items"][1]["params"] = {}
    assert c.put(f"/connections/{cid}/map", json=bad).status_code == 422          # good count needs ideal cycle
    bad = mapping(ids)
    bad["items"][0]["role"] = "temperature"
    assert c.put(f"/connections/{cid}/map", json=bad).status_code == 422


# ---- preview, turn on, KPIs ----------------------------------------------------------------------

def test_preview_shows_events_before_anything_is_saved(env, monkeypatch):
    c, _who, _conns, kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    res = upload(c, cid)
    assert (res["received"], res["accepted"], res["unmapped"], res["rebuilt"]) == (16, 16, 1, None)
    assert kpis.events == [] and kpis.runs == []                                  # not on yet: nothing derived
    p = c.get(f"/connections/{cid}/preview", params={"minutes": 120}).json()
    assert [(e["state"], e["start"][11:16], e["reason_code"], e["planned"]) for e in p["events"]] == [
        ("running", "06:00", None, False), ("faulted", "06:30", "F12", False), ("running", "06:40", None, False),
        ("stopped", "07:10", "CO", True), ("running", "07:30", None, False)]
    (m,) = p["machines"]
    assert m["machine_name"] == "Filler 3" and m["availability"] == pytest.approx(0.9)
    assert m["oee"] == pytest.approx(1300 * 2 / 6000)
    assert m["downtime_minutes"] == 10 and m["mtbf_minutes"] == 90 and m["mttr_minutes"] == 10
    assert p["events"][1]["refs"][0].startswith("ns=2;s=Filler3.State@")      # traceable to raw values
    assert p["window_minutes"] == 120


def test_turn_on_writes_kpi_rows_and_the_line_kpis_show_oee(env):
    c, _who, _conns, kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid)
    r = c.post(f"/connections/{cid}/status", json={"on": True})
    assert r.status_code == 200 and r.json()["status"] == "on"
    assert [(e.reason_code, e.planned) for e in kpis.events] == [("F12", False), ("CO", True)]
    assert sorted((r_.started_at.hour, r_.good, r_.scrap) for r_ in kpis.runs) == [(6, 700, 10), (7, 600, 0)]
    k = c.get(f"/lines/{ids['line']}/kpis", params={"days": 1, "end": iso(t(8))}).json()
    (fm,) = [m for m in k["by_machine"] if m["key"] == str(ids["filler"])]
    assert fm["availability"] == pytest.approx(0.9) and fm["oee"] == pytest.approx(1300 * 2 / 6000)
    assert k["reliability"][0]["mtbf_minutes"] == 90
    # more values later: the rows are rebuilt, never duplicated
    upload(c, cid, [("ns=2;s=Filler3.Good", t(7, 59, 59), 2300)])
    assert len(kpis.events) == 2 and len(kpis.runs) == 2
    c.post(f"/connections/{cid}/status", json={"on": False})
    assert c.get(f"/connections/{cid}").json()["status"] == "off"


def test_cannot_turn_on_before_mapping(env):
    c, *_rest, ids = env
    cid = make_conn(c, ids)["id"]
    r = c.post(f"/connections/{cid}/status", json={"on": True})
    assert r.status_code == 422 and "map" in r.json()["error"]["message"]


def test_shift_calendar_keeps_off_shift_time_out(env, monkeypatch):
    c, _who, _conns, kpis, _inc, ids = env
    from types import SimpleNamespace
    store.shifts.calendars[ids["line"]] = SimpleNamespace(tz="UTC", shifts=[{"name": "Early", "start": "06:00",
                                                                           "end": "07:00"}])
    cid = wizard_to_mapped(c, ids)
    upload(c, cid)
    c.post(f"/connections/{cid}/status", json={"on": True})
    assert [(r_.shift, r_.started_at.hour) for r_ in kpis.runs] == [("Early", 6)]


# ---- automation ----------------------------------------------------------------------------------

def test_fault_opens_an_incident_only_when_the_rule_is_on(env):
    c, _who, _conns, kpis, incidents, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid, SIGNALS[:5])
    c.post(f"/connections/{cid}/status", json={"on": True})
    assert incidents.opened == []                                                  # off by default
    r = c.put(f"/connections/{cid}/automation", json={"open_incident_on_fault": True})
    assert r.json()["automation"] == {"open_incident_on_fault": True}
    out = upload(c, cid, [("ns=2;s=Filler3.State", t(7, 40), 1), ("ns=2;s=Filler3.Fault", t(7, 44, 59), "F12"),
                          ("ns=2;s=Filler3.State", t(7, 45), 3)])
    (inc,) = incidents.opened
    assert inc.fault_code == "F12" and inc.machine_id == ids["filler"] and "Jam at infeed" in inc.title
    (o,) = out["incidents_opened"]
    assert o["troubleshoot_url"] == f"/machines/{ids['filler']}/troubleshoot?fault=F12"
    upload(c, cid, [("ns=2;s=Filler3.Good", t(7, 50), 2000)])                       # same fault: no second incident
    assert len(incidents.opened) == 1


# ---- health ----------------------------------------------------------------------------------------

def test_health_reports_drift_stale_tags_and_down(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid, [("ns=2;s=Filler3.State", t(7, 58), 1), ("ns=2;s=Filler3.Good", t(7, 30), 5)])
    r = c.post(f"/connections/{cid}/collector/health",
               json={"status": "up", "buffered": 0, "sent_at": iso(NOW - timedelta(seconds=120))})
    assert r.status_code == 200
    h = c.get(f"/connections/{cid}/health").json()
    assert h["status"] == "degraded" and h["clock_drift_seconds"] == pytest.approx(120)
    assert "ns=2;s=Filler3.Good" in h["stale"] and any("clock" in w for w in h["warnings"])
    sig = {s["address"]: s for s in h["signals"]}
    assert sig["ns=2;s=Filler3.State"]["stale"] is False and sig["ns=2;s=Filler3.Good"]["stale"] is True
    c.post(f"/connections/{cid}/collector/health", json={"status": "down", "buffered": 40, "error": "PLC unreachable",
                                                        "sent_at": iso(NOW)})
    h = c.get(f"/connections/{cid}/health").json()
    assert h["status"] == "down" and h["alert"] == "Connection down: Line 1 KepServer (Bottling line 1)"
    assert c.get(f"/connections/{cid}/events").json()["items"][0]["kind"] == "down"
    c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 0, "sent_at": iso(NOW)})
    assert c.get(f"/connections/{cid}/events").json()["items"][0]["kind"] == "up"


def test_quiet_and_a_resubscribe_show_in_data_health(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    post = f"/connections/{cid}/collector/health"
    upload(c, cid, [("ns=2;s=Filler3.State", t(7, 59), 1), ("ns=2;s=Filler3.Good", t(7, 59), 5)])
    assert c.post(post, json={"status": "down", "buffered": 0}).status_code == 200
    assert c.post(post, json={"status": "quiet", "buffered": 0, "quiet_for_s": 600}).status_code == 200
    assert c.get(f"/connections/{cid}/events").json()["items"][0]["kind"] == "up"          # connected again
    h = c.get(f"/connections/{cid}/health").json()
    assert h["collector"] == "quiet" and h["status"] != "down" and h["alert"] is None
    since = (NOW - timedelta(seconds=600)).strftime("%Y-%m-%d %H:%M")
    assert f"connected, no new values since {since} UTC" in h["warnings"]

    again = {"ago_s": 60, "reason": "the server holds newer values than were delivered", "count": 1}
    assert c.post(post, json={"status": "up", "buffered": 0, "resubscribed": again}).status_code == 200
    at = (NOW - timedelta(seconds=60)).strftime("%Y-%m-%d %H:%M")
    said = f"the collector subscribed again at {at} UTC: {again['reason']}"
    h = c.get(f"/connections/{cid}/health").json()
    assert said in h["warnings"] and not any("no new values" in w for w in h["warnings"])

    def logged():
        return [e for e in c.get(f"/connections/{cid}/events").json()["items"] if e["kind"] == "degraded"]

    assert len(logged()) == 1 and said in logged()[0]["detail"]["warnings"]
    c.post(post, json={"status": "up", "buffered": 0, "resubscribed": {**again, "ago_s": 62}})   # the same one
    assert len(logged()) == 1
    c.post(post, json={"status": "up", "buffered": 0})                  # a restarted collector does not erase it
    assert said in c.get(f"/connections/{cid}/health").json()["warnings"]
    c.post(post, json={"status": "up", "buffered": 0, "resubscribed": {**again, "ago_s": 1, "count": 2}})
    assert len(logged()) == 2


# ---- isolation and scopes ----------------------------------------------------------------------------

def test_another_tenant_sees_nothing(env):
    c, who, *_rest, ids = env
    cid = wizard_to_mapped(c, ids)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/connections/{cid}").status_code == 404
    assert c.get("/connections").json()["items"] == []
    assert c.post(f"/connections/{cid}/collector/signals", json={"items": []}).status_code == 404
    assert c.post("/connections", json={"line_id": str(ids["line"]), "kind": "opcua",
                                        "endpoint_label": "x"}).status_code == 404


def test_signal_upload_limits_and_validation(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    naive = c.post(f"/connections/{cid}/collector/signals",
                   json={"items": [{"address": "a", "ts": "2026-12-01T06:00:00", "value": 1}]})
    assert naive.status_code == 422
    too_many = {"items": [{"address": "a", "ts": iso(t(6)), "value": i} for i in range(5001)]}
    assert c.post(f"/connections/{cid}/collector/signals", json=too_many).status_code == 422


def test_scopes_collector_key_uploads_but_cannot_map(env, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    keys = InMemoryKeyStore()
    keys.add("k-ingest", ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                                      name="line 1 collector", created_by=principal().user_id))
    keys.add("k-read", ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"plant:read"}),
                                    name="viewer", created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    http = TestClient(app, base_url="https://api.example.test", raise_server_exceptions=False)
    col = {"X-API-Key": "k-ingest"}
    assert http.get(f"/connections/{cid}/collector/map", headers=col).status_code == 200
    assert http.post(f"/connections/{cid}/collector/signals", headers=col, json={"items": []}).status_code == 200
    assert http.get("/collector/connections", headers=col).status_code == 200
    assert http.get("/collector/connections", headers={"X-API-Key": "k-read"}).status_code == 403
    assert http.put(f"/connections/{cid}/map", headers=col, json=mapping(ids)).status_code == 403
    assert http.post(f"/connections/{cid}/status", headers=col, json={"on": True}).status_code == 403
    viewer = {"X-API-Key": "k-read"}
    assert http.get(f"/connections/{cid}", headers=viewer).status_code == 200
    assert http.post(f"/connections/{cid}/collector/signals", headers=viewer, json={"items": []}).status_code == 403


# ---- edge that never loses data (brief 283) ------------------------------------------------------------

def _batch(cid, c, items, **extra):
    return c.post(f"/connections/{cid}/collector/signals",
                  json={"items": [{"address": a, "ts": iso(ts), "value": v} for a, ts, v in items], **extra})


def test_a_resent_batch_is_stored_once_and_reported_as_a_replay(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    items = [("ns=2;s=Filler3.State", t(7, 58), 1), ("ns=2;s=Filler3.Good", t(7, 58), 10)]
    first = _batch(cid, c, items, batch_id="b" * 32, seq=1).json()
    again = _batch(cid, c, items, batch_id="b" * 32, seq=1).json()          # the answer was lost, the collector resends
    assert (first["accepted"], first["replayed"], first["batch_id"]) == (2, False, "b" * 32)
    assert (again["accepted"], again["duplicates"], again["replayed"]) == (0, 2, True)


def test_a_late_batch_is_valid_and_marked_as_backfill(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    out = _batch(cid, c, [("ns=2;s=Filler3.State", t(3), 1)], batch_id="c" * 32, late=True).json()
    assert (out["accepted"], out["late"]) == (1, 1)
    live = _batch(cid, c, [("ns=2;s=Filler3.State", t(7, 59), 0)], batch_id="d" * 32).json()
    assert (live["accepted"], live["late"]) == (1, 0)


def test_edge_health_from_the_collector_shows_in_data_health(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    edge = {"samples_per_minute": {str(ids["filler"]): 120}, "lag_seconds": 12.5, "buffer_depth": 40,
            "evicted": 3, "early_evicted": 3, "last_error": "HTTP 503", "clock_skew_s": 300.0,
            "warnings": ["the disk buffer is full: 3 value(s) younger than 7 days were dropped oldest-first."]}
    r = c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 40, "edge": edge,
                                                            "sent_at": iso(NOW)})
    assert r.status_code == 200
    h = c.get(f"/connections/{cid}/health").json()
    assert h["edge"]["samples_per_minute"] == {str(ids["filler"]): 120} and h["edge"]["buffer_depth"] == 40
    assert any("disk buffer is full" in w for w in h["warnings"])
    _batch(cid, c, [("ns=2;s=Filler3.State", t(7, 59), 1)], batch_id="e" * 32, edge={**edge, "buffer_depth": 0})
    assert c.get(f"/connections/{cid}/health").json()["edge"]["buffer_depth"] == 0
    assert c.get(f"/connections/{cid}/health").json()["collector"] == "up"       # the heartbeat fields stay


def test_edge_health_refuses_unknown_fields(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    r = c.post(f"/connections/{cid}/collector/health", json={"status": "up", "edge": {"write_tag": "x"}})
    assert r.status_code == 422


# ---- brief 334: the installed service --------------------------------------------------------------

def beat(c, cid, **body):
    r = c.post(f"/connections/{cid}/collector/health", json={"sent_at": iso(NOW), **body})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_collector_can_list_connections_to_run(env):
    c, _, _, _, _, ids = env
    made = make_conn(c, ids, kind="plc")
    got = c.get("/collector/connections").json()
    assert got["items"] == [{"id": made["id"], "kind": "plc", "endpoint_label": "Line 1 KepServer",
                             "line_name": "Bottling line 1", "status": "draft"}]
    assert got["next_cursor"] is None


def test_the_list_needs_the_collector_scope_and_stays_in_its_company(env):
    c, who, _, _, _, ids = env
    make_conn(c, ids)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/collector/connections").json()["items"] == []


def test_waiting_for_its_password_is_said_in_plain_words_and_is_not_down(env):
    c, _, _, _, _, ids = env
    cid = make_conn(c, ids)["id"]
    out = beat(c, cid, status="waiting", waiting_for="setup")
    assert out["health"]["collector"] == "waiting" and out["health"]["waiting_for"] == "setup"
    h = c.get(f"/connections/{cid}/health").json()
    assert h["status"] == "degraded" and h["alert"] is None
    assert h["warnings"][0] == "waiting for its password on the plant PC"
    assert [e["kind"] for e in c.get(f"/connections/{cid}/events").json()["items"]] == ["created"]
    assert beat(c, cid, status="up")["health"]["collector"] == "up"


def test_a_second_plant_pc_without_it_does_not_overrule_the_one_reading_it(env, monkeypatch):
    c, _, _, _, _, ids = env
    cid = make_conn(c, ids)["id"]
    beat(c, cid, status="up")
    assert beat(c, cid, status="waiting", waiting_for="setup")["health"]["collector"] == "up"
    assert beat(c, cid, status="waiting", waiting_for="password")["health"]["collector"] == "up"
    monkeypatch.setattr(routes, "_now", lambda: NOW + timedelta(minutes=10))     # the reading one has gone silent
    assert beat(c, cid, status="waiting", waiting_for="setup")["health"]["collector"] == "up"
    assert beat(c, cid, status="waiting", waiting_for="password")["health"]["collector"] == "waiting"


# ---- stretches that could not be read (brief 336) -----------------------------------------------

def test_a_reported_gap_is_taken_out_of_the_kpis_and_shown_with_them(env):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid)
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200

    def line():
        r = c.get(f"/lines/{ids['line']}/kpis", params={"days": 1, "end": iso(t(8))})
        assert r.status_code == 200, r.text
        return r.json()

    before = line()
    assert before["gaps"] == []
    body = {"items": [{"start": iso(t(6, 45)), "end": iso(t(7, 15)), "reason": "the link dropped",
                       "addresses": ["ns=2;s=Filler3.State"]}]}
    r = c.post(f"/connections/{cid}/collector/gaps", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["saved"] == 1 and r.json()["rebuilt"] is not None
    after = line()
    assert [(g["start"], g["end"]) for g in after["gaps"]] == [(iso(t(6, 45)), iso(t(7, 15)))]
    assert after["data"]["runs"] >= 1 and after != before
    assert c.post(f"/connections/{cid}/collector/gaps", json=body).status_code == 200    # a resend is one gap
    assert line()["gaps"] == after["gaps"]


def test_a_gap_must_end_after_it_starts_and_stays_with_its_tenant(env):
    c, who, *_rest, ids = env
    cid = wizard_to_mapped(c, ids)
    bad = {"items": [{"start": iso(t(7)), "end": iso(t(7)), "reason": "x"}]}
    assert c.post(f"/connections/{cid}/collector/gaps", json=bad).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B)
    good = {"items": [{"start": iso(t(7)), "end": iso(t(8)), "reason": "x"}]}
    assert c.post(f"/connections/{cid}/collector/gaps", json=good).status_code == 404


def test_the_map_is_told_each_machine_state_of_a_connected_line(env):
    """Brief 345: the rehearsal found that a connection wrote stops and counts but never the live state, so the map and
    "fix it from the map" saw every connected machine as unknown."""
    c, _who, conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid)
    assert conns.live == {}                                            # not turned on: nothing is shown
    c.post(f"/connections/{cid}/status", json={"on": True})
    upload(c, cid, [("ns=2;s=Filler3.Fault", t(7, 49, 59), "F12"), ("ns=2;s=Filler3.State", t(7, 50), 3)])
    got = conns.live[ids["filler"]]
    assert (got.state, got.since, got.reason_code, got.reason_text) == ("faulted", t(7, 50), "F12", "Jam at infeed")
    assert ids["capper"] not in conns.live                             # no run state mapped: nothing is claimed
    upload(c, cid, [("ns=2;s=Filler3.Fault", t(7, 55), ""), ("ns=2;s=Filler3.State", t(7, 55), 1)])
    assert (conns.live[ids["filler"]].state, conns.live[ids["filler"]].reason_code) == ("running", None)


def test_a_heartbeat_keeps_the_state_fresh_and_a_source_that_is_down_does_not(env):
    c, _who, conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid)
    c.post(f"/connections/{cid}/status", json={"on": True})
    for status, want in (("down", 0), ("up", 1), ("quiet", 2)):
        r = c.post(f"/connections/{cid}/collector/health", json={"status": status, "sent_at": iso(NOW)})
        assert r.status_code == 200, r.text
        assert conns.touched == want, status


def test_a_source_whose_clock_is_behind_is_not_credited_with_the_time_in_between(env, monkeypatch):
    """Brief 345: a PLC 7 minutes behind was shown running 7 minutes longer than it did, because rows were built to
    now. They are built only as far as the source's own time has reached."""
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    c.post(f"/connections/{cid}/status", json={"on": True})
    for i in range(12):                                     # twelve uploads, every value 7 minutes old on arrival
        now = t(7, 30 + i)
        monkeypatch.setattr(routes, "_now", lambda now=now: now)
        items = [("ns=2;s=Filler3.Good", now - timedelta(minutes=7), 100 + i)]
        if i == 0:
            items.append(("ns=2;s=Filler3.State", now - timedelta(minutes=7), 1))
        upload(c, cid, items, sent_at=now)
    r = c.get(f"/lines/{ids['line']}/kpis", params={"days": 1, "end": iso(t(8))})
    (m,) = [x for x in r.json()["by_machine"] if x["key"] == str(ids["filler"])]
    assert m["inputs"]["period_minutes"] == pytest.approx(11, abs=0.05)


def test_a_source_that_is_down_is_shown_as_not_read_until_it_answers_again(env):
    """Brief 345: a PLC that went away for good was never shown as a gap: a gap is posted only when it comes back."""
    c, _who, _conns, _kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    upload(c, cid)
    c.post(f"/connections/{cid}/status", json={"on": True})

    def gaps():
        r = c.get(f"/lines/{ids['line']}/kpis", params={"days": 1, "end": iso(t(9))})
        assert r.status_code == 200, r.text
        return r.json()["gaps"]

    for status in ("up", "quiet"):
        c.post(f"/connections/{cid}/collector/health", json={"status": status, "sent_at": iso(NOW)})
        assert gaps() == []
    c.post(f"/connections/{cid}/collector/health", json={"status": "down", "sent_at": iso(NOW)})
    (got,) = gaps()
    assert (got["start"], got["end"]) == (iso(t(7, 59, 59)), iso(t(9)))
    assert "Line 1 KepServer" in got["reason"]
    c.post(f"/connections/{cid}/collector/health", json={"status": "up", "sent_at": iso(NOW)})
    assert gaps() == []


def test_a_source_that_is_down_is_not_counted_past_its_last_value(env, monkeypatch):
    """Brief 345: the last upload built the rows to "now", so the seconds after the last value of a lost PLC were
    counted as running while the same page said they could not be read."""
    c, _who, _conns, kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    monkeypatch.setattr(routes, "_now", lambda: t(8, 30))
    upload(c, cid)
    c.post(f"/connections/{cid}/status", json={"on": True})
    built_to = lambda: max(r.ended_at for r in kpis.runs)                    # noqa: E731
    assert built_to() == t(8, 30)
    c.post(f"/connections/{cid}/collector/health", json={"status": "down", "sent_at": iso(t(8, 30))})
    just_after_the_last = lambda: timedelta(0) < built_to() - t(7, 59, 59) < timedelta(seconds=1)   # noqa: E731
    assert just_after_the_last()
    assert sum(r.good for r in kpis.runs) == 1300                            # the last value itself still counts
    upload(c, cid, [("ns=2;s=Filler3.Good", t(7, 59, 58), 2299)])            # what the collector still held
    assert just_after_the_last() and sum(r.good for r in kpis.runs) == 1300


# ---- brief 362: a long outage ------------------------------------------------------------------------

def _week(minutes=360):
    """Six hours from 02:00: a count a minute, a stop every 47 minutes, a fault code with it."""
    out = [("ns=2;s=Filler3.State", t(2), 1), ("ns=2;s=Filler3.Good", t(2), 0), ("ns=2;s=Filler3.Reject", t(2), 0)]
    for m in range(1, minutes):
        at = t(2 + m // 60, m % 60)
        out.append(("ns=2;s=Filler3.Good", at, m * 20))
        if m % 47 == 0:
            out += [("ns=2;s=Filler3.Fault", at, "F12"), ("ns=2;s=Filler3.State", at, 3)]
        if m % 47 == 9:
            out += [("ns=2;s=Filler3.Fault", at, ""), ("ns=2;s=Filler3.State", at, 1)]
    return out


def _derived(kpis, cid):
    tag = f"conn:{cid}"
    return (sorted((e.started_at, e.ended_at, e.reason_code) for e in kpis.events if e.source_file == tag),
            sorted((r.started_at, r.ended_at, r.good, r.scrap) for r in kpis.runs if r.source_file == tag))


def _send(c, cid, items, size):
    out = []
    for i in range(0, len(items), size):
        r = _batch(cid, c, items[i:i + size])
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def _as_the_collector(c, cid, items, size, waiting):
    """Batches as the plant PC sends them: each says what it still holds (`waiting`: what stays queued behind these)."""
    out = []
    for i in range(0, len(items), size):
        queued = items[i:] + waiting
        r = _batch(cid, c, items[i:i + size], late=items[i][1] < t(7, 30), edge={
            "buffer_depth": len(queued), "oldest_buffered_ts": iso(min(x[1] for x in queued))})
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def test_live_values_sent_beside_a_backlog_give_the_same_stops_and_counts(env):
    c, _who, _conns, kpis, _inc, ids = env
    day = _week()
    in_order, beside = wizard_to_mapped(c, ids), wizard_to_mapped(c, ids)
    for cid in (in_order, beside):
        assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    _send(c, in_order, day, 40)
    live = [x for x in day if x[1] >= t(7, 30)]                  # read after the link came back
    backlog = [x for x in day if x[1] < t(7, 30)]
    _as_the_collector(c, beside, live, 40, backlog)
    old = _as_the_collector(c, beside, backlog, 40, [])
    ends = [datetime.fromisoformat(o["rebuilt"]["end"]) for o in old if o["rebuilt"]]
    assert ends[0] <= t(5) and ends[-1] == NOW                   # bounded while far behind, to now once caught up
    assert _derived(kpis, beside) == _derived(kpis, in_order) and _derived(kpis, beside)[0]


def test_a_thinned_stretch_is_logged_and_takes_nothing_out_of_the_numbers(env):
    c, _who, conns, kpis, _inc, ids = env
    cid = wizard_to_mapped(c, ids)
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    _send(c, cid, _week(), 500)
    before = _derived(kpis, cid)
    body = {"items": [{"start": iso(t(3)), "end": iso(t(4)), "reason": "thinned", "addresses": ["ns=2;s=Speed"],
                       "thinned": 3000}]}
    for _ in range(2):                                           # an answer lost on the way: sent again
        r = c.post(f"/connections/{cid}/collector/gaps", json=body)
        assert r.status_code == 200 and r.json() == {"saved": 1, "rebuilt": None}, r.text
    assert _derived(kpis, cid) == before and not any(conns.gaps.values())
    said = [e for e in c.get(f"/connections/{cid}/events").json()["items"] if e["detail"].get("values_removed") == 3000]
    assert len(said) == 1 and said[0]["kind"] == "degraded"
