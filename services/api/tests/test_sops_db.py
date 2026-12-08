"""SOP and skills routes on a real Postgres (migrations through 0030, RLS): resolved incident -> cited AI draft
(scripted model) -> rules.sop -> store.sops -> approve, PDF, sign-off -> skills matrix with evidence -> a supervisor
confirms a level. Needs STORE_TEST_DATABASE_URL; skips otherwise.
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
SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "review:write"})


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
        if raw.execute("select to_regclass('public.sop')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0030 existed
                files = [REPO / "db" / "migrations" / "0030_sops_skills.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("SOP Tenant A", "SOP Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


class Scripted:
    def __init__(self, ids):
        self.ids = ids

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        ev, photo = self.ids
        body = {"sop": {"hazards": [{"kind": "pneumatic", "text": "Stored air", "cites": [f"ev:{ev}"]}],
                        "ppe": [{"text": "Safety glasses", "cites": [f"ev:{ev}"]}],
                        "tools": [{"text": "Cup tool", "cites": [f"ev:{ev}"]}],
                        "steps": [{"kind": "isolate", "text": "Lock out and bleed air", "cites": [f"ev:{ev}"]},
                                  {"kind": "hands_on", "text": "Fit new cups", "cites": [f"ev:{ev}"],
                                   "photo": f"photo:{photo}"},
                                  {"kind": "restore", "text": "Remove lock", "cites": [f"ev:{ev}"]},
                                  {"kind": "verify", "text": "Vacuum 0.6 bar", "cites": [f"ev:{ev}"]}]}}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(500, 100))


@pytest.fixture
def env(engine, tenants, monkeypatch):
    import store
    from incidents_fake import FakeIncidents
    from store import lines, machines, plants, tenant_session
    from v3_harness import FakeSession, make_client, principal

    from api.routes import sops as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(store, "sops", None, raising=False)            # the route falls back to the real module
    monkeypatch.setattr(store, "problem_reports", None, raising=False)
    inc = FakeIncidents()                                               # brief 88 contract, for the timeline read
    monkeypatch.setattr(store, "incidents", inc, raising=False)
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"SOP plant {uuid.uuid4().hex[:5]}").id, "Pack line 4")
        m = machines.create(s, line.id, "Palletizing robot")
        i = inc.add(FakeSession(tid, uid), machine_id=m.id, line_id=line.id, title="Palletizer drops cartons",
                    fault_code="E-101", started_at=T0, resolved_at=T0 + timedelta(minutes=40))
        # the same incident in Postgres, so the skills evidence (store.sops.incident_work) sees who fixed it
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, "
                            "fault_code, started_at, opened_by, owner_id, resolved_at, fix_text) values (:id, :t, :m, "
                            ":l, :ti, 'resolved', 2, 'E-101', :st, :u, :u, :st + interval '40 minutes', 'Cups')"),
                       {"id": i.id, "t": tid, "m": m.id, "l": line.id, "ti": i.title, "st": T0, "u": uid})
    ev = inc.log(i, "check", "Locked out, bled the air, fitted cups", ts=T0 + timedelta(minutes=20), result="worked")
    photo = inc.log(i, "photo", "Cracked lip", ts=T0 + timedelta(minutes=21), data={"photo_ref": "doc:1"})
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_sop_llm] = lambda: Scripted((ev.id, photo.id))
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    return c, who, {"incident": i, "machine": m.id, "line": line.id, "user": uid}


def test_full_flow_on_postgres(env, tenants):
    c, who, ids = env
    r = c.post(f"/incidents/{ids['incident'].id}/sops", json={"kind": "sop"})
    assert r.status_code == 201, r.text
    x = r.json()
    assert x["check"]["ready"] and x["doc"]["steps"][1]["photo"]["incident_id"] == str(ids["incident"].id)
    assert c.post(f"/sops/{x['id']}/status", json={"status": "in_review"}).status_code == 200
    assert c.post(f"/sops/{x['id']}/status", json={"status": "approved"}).json()["status"] == "approved"
    assert c.get(f"/sops/{x['id']}/export.pdf", params={"version": 1}).content.startswith(b"%PDF")
    got = c.get(f"/machines/{ids['machine']}/sops", params={"fault_code": "e-101"}).json()["items"]
    assert [g["id"] for g in got] == [x["id"]]

    ana = c.post(f"/lines/{ids['line']}/people", json={"name": "Ana", "shift": "day"}).json()
    ben = c.post(f"/lines/{ids['line']}/people", json={"name": "Ben", "shift": "night"}).json()
    so = c.post(f"/sops/{x['id']}/signoffs", json={"person_id": ben["id"], "trainer_person_id": ana["id"]})
    assert so.status_code == 201, so.text
    m = c.get(f"/lines/{ids['line']}/skills").json()
    key = f"machine:{ids['machine']}"
    ben_cell = next(cl for cl in m["cells"] if cl["person_id"] == ben["id"] and cl["skill_key"] == key)
    assert (ben_cell["level"], ben_cell["proposed_level"]) == (0, 2)
    assert {(g["skill_key"], g["shift"]) for g in m["gaps"]} >= {(key, "day"), (key, "night")}
    lv = c.put(f"/lines/{ids['line']}/skills/levels", json={"person_id": ben["id"], "skill_key": key, "level": 2})
    assert lv.status_code == 200, lv.text
    assert lv.json()["evidence"][0]["kind"] == "sop_signoff"
    m = c.get(f"/lines/{ids['line']}/skills").json()
    assert next(cl for cl in m["cells"] if cl["person_id"] == ben["id"] and cl["skill_key"] == key)["level"] == 2
    assert next(g for g in m["gaps"] if g["skill_key"] == key and g["shift"] == "night")["severity"] == "single"

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.get(f"/sops/{x['id']}").status_code == 404
    assert c.get(f"/lines/{ids['line']}/skills").status_code == 404
    assert c.get(f"/machines/{ids['machine']}/sops").status_code == 404
