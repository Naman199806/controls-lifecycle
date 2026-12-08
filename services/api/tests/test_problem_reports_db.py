"""Problem report routes on a real Postgres (migrations through 0026, RLS): incident (contract fake for brief 88)
-> AI draft (FakeLLM) -> rules.problem_solving -> store.problem_reports -> review, approve, PDF, confirmed knowledge.
Needs STORE_TEST_DATABASE_URL; skips otherwise.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
T0 = datetime(2026, 11, 20, 2, 10, tzinfo=timezone.utc)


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
        if raw.execute("select to_regclass('public.problem_report')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0026 existed
                files = [REPO / "db" / "migrations" / "0026_problem_reports.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("PS Tenant A", "PS Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


class Scripted:
    def __init__(self, ev_id):
        self.ev_id = ev_id

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        body = {"disciplines": {"D3": {"root_cause": {"text": "Suspected worn vacuum cups",
                                                      "cites": [f"ev:{self.ev_id}"]}}}}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(500, 100))


@pytest.fixture
def env(engine, tenants, monkeypatch):
    import store
    from incidents_fake import FakeIncidents
    from store import lines, machines, plants, tenant_session
    from v3_harness import FakeSession, make_client, principal

    from api.routes import problem_reports as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(store, "problem_reports", None, raising=False)    # the route falls back to the real module
    inc = FakeIncidents()
    monkeypatch.setattr(store, "incidents", inc, raising=False)
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"PS plant {uuid.uuid4().hex[:5]}").id, "Pack line 4")
        m = machines.create(s, line.id, "Palletizing robot", oem="Acme Robotics", model="PX-9")
        i = inc.add(FakeSession(tid, uid), machine_id=m.id, line_id=line.id, title="Palletizer drops cartons",
                    fault_code="E-101", started_at=T0, resolved_at=T0 + timedelta(minutes=40))
        if s.conn.execute(text("select to_regclass('public.incident') is not null")).scalar():
            s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, "
                                "fault_code, started_at, opened_by) values (:id, :t, :m, :l, :ti, 'resolved', 2, "
                                "'E-101', :st, :u)"),
                           {"id": i.id, "t": tid, "m": m.id, "l": line.id, "ti": i.title, "st": T0, "u": uid})
    ev = inc.log(i, "check", "Vacuum at gripper 0.2 bar, expected 0.6", ts=T0 + timedelta(minutes=20))
    inc.act(i, "preventive", "Add cup swap to the 4-month PM")
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_problem_report_llm] = lambda: Scripted(ev.id)
    who.current = principal(tenant=tid, user=uid,
                            scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
    return c, who, {"incident": i, "event": ev, "machine": m.id, "line": line.id}


def test_full_flow_on_postgres(env, tenants):
    c, who, ids = env
    r = c.post(f"/incidents/{ids['incident'].id}/reports", json={"kind": "3d"})
    assert r.status_code == 201, r.text
    rep = r.json()
    rid = rep["id"]
    assert rep["disciplines"]["D3"]["text"]["root_cause"] == "Suspected worn vacuum cups"
    assert rep["draft"]["fields"]["D3.root_cause"]["cites"] == [f"ev:{ids['event'].id}"]
    d = rep["disciplines"]
    d["D2"]["text"]["containment"] = "Spare cups fitted"
    d["D3"]["text"].update(corrective_action="Cup PM", verification="No drops in 2 weeks")
    d["D3"]["actions"][0].update(owner="M. Diaz", due_on="2026-12-15")
    rca = {"root_causes": [{"statement": "Worn vacuum cups", "category": "material",
                            "evidence": [{"kind": "event", "ref": str(ids["event"].id), "label": "0.2 bar"}]}]}
    r = c.put(f"/problem-reports/{rid}", json={"disciplines": d, "rca": rca})
    assert r.status_code == 200 and r.json()["check"]["ready"], r.text
    assert c.post(f"/problem-reports/{rid}/status", json={"status": "in_review"}).status_code == 200
    ok = c.post(f"/problem-reports/{rid}/status", json={"status": "approved"}).json()
    assert ok["status"] == "approved" and ok["root_cause_category"] == "material"
    k = c.get(f"/machines/{ids['machine']}/confirmed-knowledge", params={"fault_code": "e-101"}).json()
    assert [x["report_id"] for x in k["items"]] == [rid] and k["items"][0]["match"] == "machine_and_fault_code"
    pdf = c.get(f"/problem-reports/{rid}/export.pdf", params={"version": 1})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    line = c.get(f"/lines/{ids['line']}/problem-solving").json()
    assert [a["title"] for a in line["open_long_term_actions"]] == ["Add cup swap to the 4-month PM"]
    assert line["counts"]["approved"] == 1

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=who.current.scopes)
    assert c.get(f"/problem-reports/{rid}").status_code == 404
    assert c.get(f"/lines/{ids['line']}/problem-solving").status_code == 404
    assert c.get(f"/machines/{ids['machine']}/confirmed-knowledge").status_code == 404
