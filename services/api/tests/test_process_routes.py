"""Process-parameter routes (brief 77) on the in-memory store: import, specs, SPC status, chart, events,
baseline, optional AI explanation, tenant isolation and scopes. The router is mounted on a local app
here; registration in api.main is an integration note for the lead."""
from __future__ import annotations

from uuid import uuid4

import pytest

import store
from api.routes import process as process_routes
from process_fake import drift_csv, install_fake_process
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal

SPECS = "Parameter,Unit,Target,LSL,USL\nHold pressure,bar,85,82,88\nBarrel temp,degC,210,205,215\nBad,,,5,1\n"


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    fake = install_fake_process(monkeypatch, db)
    client, who = make_client(process_routes.router)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    p = store.plants.create(s, "Plant")
    ln = store.lines.create(s, p.id, "Line 4")
    m = store.machines.create(s, ln.id, "Injection press 2")
    return client, who, fake, str(m.id)


def upload(client, mid, text=None, name="historian.csv", **fields):
    return client.post(f"/machines/{mid}/process/import", files={"file": (name, text or drift_csv(), "text/csv")},
                       data=fields)


def params_by_name(client, mid):
    r = client.get(f"/machines/{mid}/process/parameters")
    assert r.status_code == 200, r.text
    return {p["name"]: p for p in r.json()["items"]}


def test_import_evaluates_every_parameter(api):
    client, _, _, mid = api
    r = upload(client, mid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["layout"] == "wide" and body["imported_samples"] == 240 and body["rejected_rows"] == 0
    by = {p["name"]: p for p in body["parameters"]}
    assert by["Hold pressure"]["status"] == "drifting" and by["Hold pressure"]["unit"] == "bar"
    assert by["Barrel temp"]["status"] == "in_control" and by["Barrel temp"]["unit"] == "degC"
    listed = params_by_name(client, mid)
    assert listed["Hold pressure"]["flag_count"] >= 1 and listed["Hold pressure"]["sample_count"] == 120
    assert listed["Hold pressure"]["center"] == pytest.approx(85.0, abs=0.01)


def test_chart_has_limits_cited_flags_and_downsampled_points(api):
    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    r = client.get(f"/process/parameters/{pid}/chart", params={"max_points": 40})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["status"] == "drifting" and c["total_samples"] == 120 and c["downsampled"] is True
    assert len(c["points"]) < 120
    assert c["limits"]["ucl"] > c["limits"]["center"] > c["limits"]["lcl"]
    assert "moving range" in c["limits"]["source"]
    assert c["baseline"]["n"] == 30
    rules = {f["rule_id"] for f in c["flags"]}
    assert "nelson_1" in rules
    for f in c["flags"]:
        assert f["source"] and "Nelson" in f["source"] and f["sample_count"] >= 1
        assert f["start_ts"] <= f["end_ts"]
    flagged = [p for p in c["points"] if p["flagged"]]
    assert flagged and all(p["ts"] >= c["flags"][0]["start_ts"] for p in flagged)
    assert c["trust_label"] == "Rule verdict"
    full = client.get(f"/process/parameters/{pid}/chart").json()
    assert full["downsampled"] is False and len(full["points"]) == 120


def test_manual_spec_reevaluates_and_validates(api):
    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    r = client.put(f"/process/parameters/{pid}/spec", json={"lsl": 82, "usl": 87, "target": 85})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["status"] == "out_of_spec" and p["spec_source"] == "manual" and p["cpk"] is not None
    c = client.get(f"/process/parameters/{pid}/chart").json()
    assert c["spec"] == {"lsl": 82.0, "usl": 87.0, "target": 85.0}
    ev = c["spec_events"]
    assert ev and ev[0]["kind"] == "above_usl" and ev[0]["peak"] > 87 and "USL 87" in ev[0]["source"]
    assert c["capability"]["cpk"] is not None and "ISO 22514" in c["capability"]["source"]
    bad = client.put(f"/process/parameters/{pid}/spec", json={"lsl": 9, "usl": 1})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "STORE_INVALID_INPUT"
    cleared = client.put(f"/process/parameters/{pid}/spec", json={}).json()
    assert cleared["lsl"] is None and cleared["status"] == "drifting"


def test_spec_csv_upload(api):
    client, _, _, mid = api
    upload(client, mid)
    r = client.post(f"/machines/{mid}/process/specs", files={"file": ("specs.csv", SPECS, "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(p["name"] for p in body["applied"]) == ["Barrel temp", "Hold pressure"]
    assert [x["row"] for x in body["rejected"]] == [4]
    by = params_by_name(client, mid)
    assert by["Barrel temp"]["spec_source"] == "csv" and by["Barrel temp"]["status"] == "in_control"
    assert by["Hold pressure"]["status"] == "out_of_spec"


def test_events_list_newest_first_with_citations_and_paging(api):
    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    client.put(f"/process/parameters/{pid}/spec", json={"lsl": 82, "usl": 87})
    got, cursor = [], None
    while True:
        page = client.get(f"/machines/{mid}/process/events",
                          params={"limit": 2, **({"cursor": cursor} if cursor else {})}).json()
        got += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(got) >= 2
    assert [e["start_ts"] for e in got] == sorted((e["start_ts"] for e in got), reverse=True)
    assert {"spc_rule", "out_of_spec"} <= {e["kind"] for e in got}
    assert all(e["citation"] and e["parameter_name"] == "Hold pressure" for e in got)
    only = client.get(f"/machines/{mid}/process/events", params={"parameter_id": pid}).json()["items"]
    assert only and all(e["parameter_id"] == pid for e in only)
    assert client.get(f"/machines/{mid}/process/events", params={"cursor": "x"}).status_code == 400


def test_baseline_window_changes_the_limits(api):
    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    r = client.put(f"/process/parameters/{pid}/baseline",
                   json={"start": "2026-11-02T09:30:00Z", "end": "2026-11-02T09:59:00Z"})
    assert r.status_code == 200, r.text
    c = client.get(f"/process/parameters/{pid}/chart").json()
    assert c["baseline"]["start_ts"].startswith("2026-11-02T09:30") and c["baseline"]["n"] == 30
    assert c["limits"]["center"] > 86          # the drifted period is now the reference
    bad = client.put(f"/process/parameters/{pid}/baseline", json={"start": "2026-11-02T10:00:00Z",
                                                                   "end": "2026-11-02T09:00:00Z"})
    assert bad.status_code == 422
    reset = client.put(f"/process/parameters/{pid}/baseline", json={"start": None, "end": None})
    assert reset.status_code == 200 and reset.json()["baseline_start"] is None


def test_long_layout_and_rejected_cells(api):
    client, _, _, mid = api
    text = ("TagName;Value;t_stamp;Units\nPress1/Torque;12,5;02.11.2026 08:00:00;Nm\n"
            "Press1/Torque;abc;02.11.2026 08:01:00;Nm\n")
    r = upload(client, mid, text)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["layout"] == "long" and body["rejected"] == [{"row": 3, "column": "Value",
                                                             "reason": "Press1/Torque is not a number: 'abc'"}]
    assert body["parameters"][0]["status"] == "insufficient_data"


def test_import_errors(api):
    client, _, _, mid = api
    r = upload(client, mid, "x", name="data.xlsx")
    assert r.status_code == 415
    r = upload(client, mid, "when,Torque\n2026-11-02,1\n")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_PROCESS_INVALID"
    r = upload(client, mid, "when,Torque\n2026-11-02,1\n", timestamp_column="when")
    assert r.status_code == 200
    r = upload(client, mid, "ts,P\n2026-11-02,1\n", layout="matrix")
    assert r.status_code == 422
    assert upload(client, str(uuid4())).status_code == 404


def test_import_row_cap(api, monkeypatch):
    client, _, _, mid = api
    monkeypatch.setattr(process_routes, "MAX_ROWS", 10)
    r = upload(client, mid)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_PROCESS_INVALID"
    assert "10" in r.json()["error"]["message"]


def test_explain_is_omitted_without_assistant_tools(api):
    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    called = []
    client.app.dependency_overrides[process_routes.llm_or_none] = lambda: called.append(1) or None
    r = client.post(f"/process/parameters/{pid}/explain")
    assert r.status_code == 200, r.text
    assert r.json()["available"] is False and r.json()["text"] is None and r.json()["reason"]


def test_explain_uses_assistant_tools_when_available(api, monkeypatch):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage

    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    llm = FakeLLM([LLMResponse(text="Likely a worn check ring; see manual p. 42 and WO-1001.",
                               usage=Usage(100, 20), model="fake-1")])
    client.app.dependency_overrides[process_routes.llm_or_none] = lambda: llm
    monkeypatch.setattr(process_routes, "assistant_tools",
                        lambda: {"search_manuals", "similar_work_orders", "list_devices"})
    r = client.post(f"/process/parameters/{pid}/explain")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True and body["label"] == "AI suggestion · needs review"
    assert "check ring" in body["text"]
    question = llm.calls[0]["messages"][-1].text
    assert "Hold pressure" in question and "nelson_1" in question and "bar" in question
    assert "compatible" not in body["text"].lower()


def test_explain_without_llm_is_omitted_even_with_tools(api, monkeypatch):
    client, _, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    client.app.dependency_overrides[process_routes.llm_or_none] = lambda: None
    monkeypatch.setattr(process_routes, "assistant_tools", lambda: {"search_manuals", "similar_work_orders"})
    assert client.post(f"/process/parameters/{pid}/explain").json()["available"] is False


def test_other_tenant_sees_nothing(api):
    client, who, _, mid = api
    upload(client, mid)
    pid = params_by_name(client, mid)["Hold pressure"]["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/process/parameters/{pid}/chart").status_code == 404
    assert client.get(f"/process/parameters/{pid}").status_code == 404
    assert client.put(f"/process/parameters/{pid}/spec", json={"usl": 1}).status_code == 404
    assert upload(client, mid).status_code == 404
    assert client.get(f"/machines/{mid}/process/parameters").json()["items"] == []


@pytest.mark.parametrize("method,path,scope", [
    ("post", "/machines/{m}/process/import", "ingest:write"),
    ("post", "/machines/{m}/process/specs", "plant:write"),
    ("get", "/machines/{m}/process/parameters", "plant:read"),
    ("get", "/machines/{m}/process/events", "plant:read"),
    ("get", "/process/parameters/{p}", "plant:read"),
    ("get", "/process/parameters/{p}/chart", "plant:read"),
    ("put", "/process/parameters/{p}/spec", "plant:write"),
    ("put", "/process/parameters/{p}/baseline", "plant:write"),
    ("post", "/process/parameters/{p}/explain", "ai:use"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(process_routes.router)
    others = frozenset({"plant:read", "plant:write", "ingest:write", "ai:use"}) - {scope}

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
    url = path.format(m=uuid4(), p=uuid4())
    kw = {"files": {"file": ("a.csv", "ts,P\n", "text/csv")}} if method == "post" and "explain" not in url else {}
    if method == "put":
        kw = {"json": {}}
    r = getattr(c, method)(url, **kw)
    assert r.status_code == 403, (url, r.status_code, r.text)
