"""MES import + line KPI routes (brief 75) on an in-memory store.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
DB-backed behaviour of store.kpis is covered in packages/store/tests/test_kpis_db.py.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from uuid import uuid4

import pytest
import store
from kpis_fake import FakeKpis, FakeRiskScores

from api.routes import kpis as kpi_routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

FIX = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"
DOWNTIME = (FIX / "mes_downtime_generic.csv").read_bytes()
COUNTS = (FIX / "mes_production_generic.csv").read_bytes()
END = "2026-12-01T00:00:00Z"


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakeKpis(db)
    monkeypatch.setattr(store, "kpis", repo, raising=False)
    risk = FakeRiskScores()
    monkeypatch.setattr(store, "risk_scores", risk, raising=False)
    client, who = make_client(kpi_routes.router)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Filler line 1")
    filler = db.insert(s, "machine", line_id=line.id, name="Filler PLC cell", criticality=5,
                       downtime_cost_per_hour=None)
    press = db.insert(s, "machine", line_id=line.id, name="Cap press", criticality=3, downtime_cost_per_hour=None,
                      external_id="CAP-PRESS-01")
    risk.scores[filler.id] = 72
    return client, who, {"line": line.id, "filler": filler.id, "press": press.id}


def upload(client, path, data, name="mes.csv", **fields):
    form = {k: (json.dumps(v) if isinstance(v, dict) else str(v)) for k, v in fields.items()}
    return client.post(path, files={"file": (name, data, "text/csv")}, data=form)


def seed(client):
    assert upload(client, "/kpis/import", DOWNTIME, "downtime.csv").status_code == 200
    assert upload(client, "/kpis/import", COUNTS, "counts.csv").status_code == 200


# ---- preview / import --------------------------------------------------------------------

def test_preview_detects_kind_and_reports_bad_rows(env):
    client, *_ = env
    r = upload(client, "/kpis/preview", DOWNTIME)
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["detected_kind"], b["kind"], b["needs_mapping"], b["file_type"]) == ("downtime", "downtime", False, "csv")
    assert b["column_map"]["reason_code"] == "Reason Code" and "planned" in b["fields"]
    assert (b["total_rows"], b["valid_rows"]) == (7, 4)
    assert {x["row"] for x in b["rejected"]} == {5, 6, 8}
    assert b["rows"][0]["row_number"] == 2


def test_preview_unknown_headers_asks_for_mapping(env):
    client, *_ = env
    text = b"When,Until,Asset no\n2026-12-01 06:00,2026-12-01 06:30,PRS-1\n"
    b = upload(client, "/kpis/preview", text).json()
    assert b["needs_mapping"] and b["detected_kind"] is None and b["headers"] == ["When", "Until", "Asset no"]
    b = upload(client, "/kpis/preview", text, kind="downtime",
               column_map={"start": "When", "end": "Until", "machine_ref": "Asset no"}).json()
    assert not b["needs_mapping"] and b["valid_rows"] == 1


def test_import_matches_machines_and_lists_unmatched(env):
    client, _, ids = env
    r = upload(client, "/kpis/import", DOWNTIME, "downtime.csv")
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["kind"], b["imported_rows"], b["rejected_rows"], b["matched_rows"], b["unmatched_rows"]) == \
        ("downtime", 4, 3, 3, 1)
    assert b["unmatched"][0]["machine_ref"] == "Bakery oven"
    assert client.get(f"/kpis/imports/{b['id']}").json()["matched_rows"] == 3


def test_import_xlsx(env):
    openpyxl = pytest.importorskip("openpyxl")
    from datetime import datetime
    client, *_ = env
    wb = openpyxl.Workbook()
    wb.active.append(["Start Time", "End Time", "Machine", "Reason"])
    wb.active.append([datetime(2026, 11, 30, 8), datetime(2026, 11, 30, 8, 20), "Cap press", "Jam"])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/kpis/import", files={"file": ("stops.xlsx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert (r.json()["file_type"], r.json()["matched_rows"]) == ("xlsx", 1)


def test_import_errors_are_clean_4xx(env):
    client, *_ = env
    r = upload(client, "/kpis/import", b"Foo,Bar\n1,2\n")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_MES_INVALID"
    assert upload(client, "/kpis/import", DOWNTIME, "stops.pdf").status_code == 415
    assert upload(client, "/kpis/import", DOWNTIME, kind="quality").status_code == 422
    assert upload(client, "/kpis/import", DOWNTIME, column_map="not json").status_code == 422


@pytest.mark.parametrize("method,path,scope", [
    ("post", "/kpis/import", "ingest:write"),
    ("post", "/kpis/preview", "ingest:write"),
    ("get", f"/kpis/imports/{uuid4()}", "plant:read"),
    ("get", f"/lines/{uuid4()}/kpis", "plant:read"),
    ("get", "/kpis/summary", "plant:read"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(kpi_routes.router)
    others = frozenset({"plant:read", "plant:write", "ingest:write"}) - {scope}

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
    kw = {"files": {"file": ("a.csv", DOWNTIME, "text/csv")}} if method == "post" else {}
    r = getattr(c, method)(path, **kw)
    assert r.status_code == 403, (path, r.status_code, r.text)


# ---- line KPIs ---------------------------------------------------------------------------

def test_line_kpis_oee_with_inputs_pareto_and_top_losses(env):
    client, _, ids = env
    seed(client)
    r = client.get(f"/lines/{ids['line']}/kpis", params={"end": END, "days": 1})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["line"] == {"id": str(ids["line"]), "name": "Filler line 1"}
    cur = b["current"]
    i = cur["inputs"]
    assert (i["period_minutes"], i["planned_downtime_minutes"], i["unplanned_downtime_minutes"]) == (1440, 30, 37)
    assert (i["good_count"], i["scrap_count"]) == (21400, 570)
    assert cur["oee"] == pytest.approx(21400 * 3 / 60 / 1410)
    assert cur["availability"] == pytest.approx(1373 / 1410)
    assert "1373" in cur["formula"]["availability"] and "ISO 22400" in cur["source"]
    assert [p["label"] for p in b["pareto_reason"]] == ["JAM · Bottle jam at infeed", "E-STOP · Emergency stop"]
    assert [p["machine_name"] for p in b["pareto_machine"]] == ["Filler PLC cell", "Cap press"]
    top = b["top_losses"][0]
    assert (top["machine_id"], top["machine_name"], top["reason_code"], top["minutes"]) == \
        (str(ids["filler"]), "Filler PLC cell", "JAM", 25)
    assert top["machine_href"] == f"/machines/{ids['filler']}" and top["risk_score"] == 72
    assert b["top_losses"][1]["risk_score"] is None
    assert [s["key"] for s in b["by_shift"]] == ["A", "B", "C"]
    assert [d["key"] for d in b["trend"]] == ["2026-11-30"]
    rel = {x["machine_name"]: x for x in b["reliability"]}
    assert rel["Filler PLC cell"]["failures"] == 1 and rel["Filler PLC cell"]["mttr_minutes"] == 25
    assert b["previous"]["oee"] is None and b["change"]["direction"] == "unknown"
    assert (b["data"]["runs"], b["data"]["events"]) == (3, 3)


def test_line_kpis_empty_window_and_bounds(env):
    client, _, ids = env
    b = client.get(f"/lines/{ids['line']}/kpis", params={"end": END}).json()
    assert b["current"]["oee"] is None and b["top_losses"] == [] and b["window"]["days"] == 7
    assert client.get(f"/lines/{ids['line']}/kpis", params={"days": 400}).status_code == 422
    assert client.get(f"/lines/{ids['line']}/kpis", params={"end": "yesterday"}).status_code == 422


def test_line_kpis_other_tenant_is_404(env):
    client, who, ids = env
    seed(client)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/lines/{ids['line']}/kpis", params={"end": END}).status_code == 404


# ---- dashboard summary -------------------------------------------------------------------

def test_summary_oee_this_week_and_top_loss(env):
    client, _, ids = env
    seed(client)
    b = client.get("/kpis/summary", params={"end": END}).json()
    assert b["has_data"] and b["window"]["days"] == 7
    assert b["current"]["oee"] == pytest.approx(21400 * 3 / 60 / 1410)
    assert b["top_loss"]["machine_name"] == "Filler PLC cell" and b["top_loss"]["line_id"] == str(ids["line"])
    assert b["top_loss"]["line_name"] == "Filler line 1"
    assert [ln["name"] for ln in b["lines"]] == ["Filler line 1"]
    assert b["lines"][0]["href"] == f"/lines/{ids['line']}/kpis"


def test_summary_without_data(env):
    client, *_ = env
    b = client.get("/kpis/summary").json()
    assert not b["has_data"] and b["top_loss"] is None and b["lines"] == []
