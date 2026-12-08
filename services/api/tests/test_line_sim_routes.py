"""Line simulation routes (brief 102) on in-memory stores. Synthetic MES data, no network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository is covered in packages/store/tests/test_line_models_db.py.
"""
from __future__ import annotations

from uuid import UUID, uuid4

import pytest
import store
from kpis_fake import FakeKpis
from line_sim_fake import FakeLineModels
from proposals_fake import FakeProposals

from api.routes import kpis as kpi_routes
from api.routes import line_sim as routes
from api.routes import proposals as proposal_routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, principal, install_fake_store, make_client

END = "2026-12-01T00:00:00Z"
DAYS = range(24, 31)          # 2026-11-24 .. 2026-11-30


def counts_csv() -> bytes:
    rows = ["Date,Shift,Line,Shift Start,Shift End,Good,Scrap,Ideal Cycle Time (s)"]
    rows += [f"2026-11-{d},A,Filler line 1,06:00,14:00,7600,150,3" for d in DAYS]
    return ("\n".join(rows) + "\n").encode()


def stops_csv() -> bytes:
    rows = ["Start Time,End Time,Machine,Line,Reason Code,Reason,Category"]
    for d in DAYS:
        rows += [f"2026-11-{d} 07:00,2026-11-{d} 07:20,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned",
                 f"2026-11-{d} 10:00,2026-11-{d} 10:20,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned",
                 f"2026-11-{d} 12:00,2026-11-{d} 12:15,Cap press,Filler line 1,TRQ,Cap torque fault,Unplanned"]
    return ("\n".join(rows) + "\n").encode()


SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", FakeKpis(db), raising=False)
    props = FakeProposals(db)
    monkeypatch.setattr(store, "proposals", props, raising=False)
    repo = FakeLineModels(db, props)
    monkeypatch.setattr(store, "line_models", repo, raising=False)
    client, who = make_client(routes.router, kpi_routes.router, proposal_routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Filler line 1")
    filler = store.machines.create(s, line.id, "Filler PLC cell")
    press = store.machines.create(s, line.id, "Cap press")
    for name, data in (("stops.csv", stops_csv()), ("counts.csv", counts_csv())):
        r = client.post("/kpis/import", files={"file": (name, data, "text/csv")})
        assert r.status_code == 200 and r.json()["matched_rows"] > 0, r.text
    return client, who, repo, props, s, {"line": line.id, "filler": filler.id, "press": press.id}


def model_url(ids, suffix=""):
    return f"/lines/{ids['line']}/sim-model{suffix}"


def build(client, ids, **kw):
    r = client.post(model_url(ids, "/build"), json={"end": END, "days": 7, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_draft_model_from_the_lines_data(env):
    client, _, _, _, _, ids = env
    r = client.get(model_url(ids), params={"end": END, "days": 7})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["saved"] is False and b["version"] is None and b["model_version"].startswith("m-")
    m = b["model"]
    assert [s["name"] for s in m["stations"]] == ["Filler PLC cell", "Cap press"]
    assert [s["key"] for s in m["stations"]] == [str(ids["filler"]), str(ids["press"])]
    jam = m["stations"][0]["stops"][0]
    assert (jam["reason_code"], jam["observed_events"], jam["mean_minutes"]) == ("JAM", 14, 20)
    assert m["actual"]["oee"] == pytest.approx(7600 * 3 / 60 / 480)
    assert m["buffers"] == [0] and any("buffer" in x.lower() for x in m["missing"])
    assert m["planned_minutes_per_week"] == pytest.approx(480 * 7)
    assert b["engine_version"] == "line-sim-1.0" and "Gershwin" in b["source"]


def test_build_edit_and_stale_save(env):
    client, _, _, _, _, ids = env
    b = build(client, ids)
    assert b["saved"] is True and b["version"] == 1
    m = b["model"]
    m["buffers"] = [400]
    r = client.put(model_url(ids), json={"model": m, "expected_version": 1})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2 and r.json()["model"]["buffers"] == [400]
    assert r.json()["model_version"] != b["model_version"]
    stale = client.put(model_url(ids), json={"model": m, "expected_version": 1})
    assert stale.status_code == 409
    m["buffers"] = [1, 2]
    bad = client.put(model_url(ids), json={"model": m, "expected_version": 2})
    assert bad.status_code == 422 and "buffer" in bad.json()["detail"]
    again = client.post(model_url(ids, "/build"), json={"end": END, "days": 7})      # no expected_version
    assert again.status_code == 409
    assert client.get(model_url(ids)).json()["version"] == 2


def test_calibration_replays_the_window(env):
    client, _, repo, _, _, ids = env
    assert client.post(model_url(ids, "/calibrate"), json={}).status_code == 409    # nothing saved yet
    build(client, ids)
    r = client.post(model_url(ids, "/calibrate"), json={"replications": 8, "seed": 3})
    assert r.status_code == 200, r.text
    b = r.json()
    cal = b["model"]["calibration"]
    assert b["model"]["calibration_status"] == cal["status"] == "calibrated", cal["message"]
    assert abs(cal["deviation_points"]) <= 5 and cal["seed"] == 3
    run = client.get(f"/sim-runs/{b['run_id']}").json()
    assert run["kind"] == "calibration" and run["calibration"]["status"] == "calibrated"
    # an edit clears the calibration
    m = b["model"]["model"]
    m["stations"][0]["cycle_seconds"] = 9.0
    r = client.put(model_url(ids), json={"model": m, "expected_version": b["model"]["version"]})
    assert r.json()["calibration_status"] is None and r.json()["calibration"] is None
    r = client.post(model_url(ids, "/calibrate"), json={"replications": 4})
    assert r.json()["model"]["calibration_status"] == "not_calibrated"


def test_what_if_reports_gain_ranges_and_bottleneck(env):
    client, _, _, _, _, ids = env
    build(client, ids)
    body = {"changes": [{"kind": "reduce_stop", "station": str(ids["filler"]), "reason_code": "JAM",
                         "reduction": 0.8}], "replications": 12, "seed": 5, "label": "Infeed guide"}
    r = client.post(f"/lines/{ids['line']}/simulate", json=body)
    assert r.status_code == 200, r.text
    run = r.json()
    res = run["result"]
    assert run["kind"] == "what_if" and run["label"] == "Infeed guide" and run["seed"] == 5
    assert res["scenario"]["oee"]["p50"] > res["baseline"]["oee"]["p50"]
    assert res["delta_oee_points"]["p10"] <= res["delta_oee_points"]["p50"] <= res["delta_oee_points"]["p90"]
    assert res["recovered_minutes_per_week"]["p50"] > 0
    assert res["baseline"]["bottleneck"]["name"] in ("Filler PLC cell", "Cap press")
    assert run["model_version"] == res["baseline"]["model_version"] and run["line_model_version"] == 1
    assert any("calibration" in w for w in run["warnings"])          # not checked yet
    # same inputs, same answer (seeded and versioned)
    again = client.post(f"/lines/{ids['line']}/simulate", json=body).json()
    assert again["result"]["delta_oee_points"] == res["delta_oee_points"]
    listed = client.get(f"/lines/{ids['line']}/sim-runs").json()["items"]
    assert [x["id"] for x in listed] == [again["id"], run["id"]]


def test_what_if_validation(env):
    client, _, _, _, _, ids = env
    build(client, ids)
    url = f"/lines/{ids['line']}/simulate"
    assert client.post(url, json={"changes": []}).status_code == 422
    r = client.post(url, json={"changes": [{"kind": "reduce_stop", "station": "nope", "reduction": 0.5}]})
    assert r.status_code == 422 and "station" in r.json()["detail"]
    r = client.post(url, json={"changes": [{"kind": "buffer", "buffer_index": 0, "capacity": 10}],
                               "replications": 5000})
    assert r.status_code == 422


def _proposal(props, s, ids, reason="JAM"):
    return props.create(s, props.ProposalIn(
        line_id=ids["line"], machine_id=ids["filler"], loss_key=f"{ids['filler']}|{reason}",
        loss_label="Filler PLC cell · JAM", loss_minutes=280, loss_events=14, loss_window_days=7, horizon="short",
        category="poka_yoke", title="Fallen-bottle sensor", what="Photo eye before the star wheel.", why="Jams",
        inputs={"loss_minutes_per_week": 280, "expected_reduction": {"low": 0.4, "high": 0.8},
                "parts_cost": {"low": 800, "high": 1200}, "labour_hours": {"low": 6, "high": 10},
                "value": {"method": "flat", "rate_per_minute": 20}},
        result={}, calculator_version="payback-1.0"))


def test_simulate_a_proposal_and_feed_its_payback(env):
    client, _, _, props, s, ids = env
    build(client, ids)
    p = _proposal(props, s, ids)
    r = client.post(f"/lines/{ids['line']}/simulate", json={"proposal_id": str(p.id), "replications": 10})
    assert r.status_code == 200, r.text
    run = r.json()
    ch = run["changes"]
    assert len(ch) == 1 and ch[0]["kind"] == "reduce_stop" and ch[0]["reason_code"] == "JAM"
    assert ch[0]["reduction"] == pytest.approx(0.6)            # middle of the proposal's expected reduction
    assert run["proposal_id"] == str(p.id) and run["label"] == "Fallen-bottle sensor"
    rec = run["result"]["recovered_minutes_per_week"]
    out = client.post(f"/sim-runs/{run['id']}/apply-to-proposal")
    assert out.status_code == 200, out.text
    got = out.json()
    assert got["inputs"]["loss_minutes_per_week"] == pytest.approx(rec["p90"], abs=1e-3)
    assert got["payback"]["recovered_minutes_per_week"]["low"] == pytest.approx(rec["p10"], abs=0.02)
    assert got["payback"]["recovered_minutes_per_week"]["high"] == pytest.approx(rec["p90"], abs=0.02)
    assert got["payback"]["payback_months"] is not None
    # a run without a proposal cannot feed one
    plain = client.post(f"/lines/{ids['line']}/simulate", json={
        "changes": [{"kind": "buffer", "buffer_index": 0, "capacity": 100}], "replications": 3}).json()
    assert client.post(f"/sim-runs/{plain['id']}/apply-to-proposal").status_code == 422


def test_proposal_reason_missing_from_the_model(env):
    client, _, _, props, s, ids = env
    build(client, ids)
    p = _proposal(props, s, ids, reason="OVERHEAT")
    r = client.post(f"/lines/{ids['line']}/simulate", json={"proposal_id": str(p.id)})
    assert r.status_code == 422 and "OVERHEAT" in r.json()["detail"]


def test_other_tenant_sees_nothing(env):
    client, who, _, _, _, ids = env
    build(client, ids)
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    body = {"changes": [{"kind": "buffer", "buffer_index": 0, "capacity": 100}], "replications": 2}
    assert client.get(model_url(ids)).status_code == 404
    assert client.post(f"/lines/{ids['line']}/simulate", json=body).status_code == 404
    assert client.get(f"/lines/{ids['line']}/sim-runs").status_code == 404
    assert client.get(f"/sim-runs/{uuid4()}").status_code == 404


LINE = uuid4()


@pytest.mark.parametrize("method,path,scope", [
    ("get", f"/lines/{LINE}/sim-model", "plant:read"),
    ("post", f"/lines/{LINE}/sim-model/build", "plant:write"),
    ("put", f"/lines/{LINE}/sim-model", "plant:write"),
    ("post", f"/lines/{LINE}/sim-model/calibrate", "plant:write"),
    ("post", f"/lines/{LINE}/simulate", "plant:write"),
    ("get", f"/lines/{LINE}/sim-runs", "plant:read"),
    ("get", f"/sim-runs/{uuid4()}", "plant:read"),
    ("post", f"/sim-runs/{uuid4()}/apply-to-proposal", "plant:write"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    others = SCOPES - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get(path) if method == "get" else getattr(c, method)(path, json={})
    assert r.status_code == 403, (path, r.status_code, r.text)
