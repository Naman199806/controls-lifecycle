"""Proposal routes on a real Postgres (migrations through 0021, RLS): store.kpis + rules.kpi -> AI (FakeLLM) ->
rules.payback -> store.proposals, with the real machine-facts loader. Needs STORE_TEST_DATABASE_URL; skips otherwise.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "fixtures"
END = "2026-12-01T00:00:00Z"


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
        if raw.execute("select to_regclass('public.improvement_proposal')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0021 existed
                files = [REPO / "db" / "migrations" / "0021_improvement_proposals.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Proposal Tenant A", "Proposal Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture(scope="module")
def plant(engine, tenants):
    from store import lines, machines, plants, tenant_session

    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, "Plant P").id, "Filler line 1")
        filler = machines.create(s, line.id, "Filler PLC cell", downtime_cost_per_hour=900)
        press = machines.create(s, line.id, "Cap press")
        s.conn.execute(text("update machine set external_id = 'CAP-PRESS-01' where id = :id"), {"id": press.id})
        # a work order on the filler: the real facts loader offers it as evidence
        s.conn.execute(text(
            "insert into work_order (tenant_id, machine_id, description, source_format, external_id, opened_at, "
            "failure_code, wo_type, match_status) values (:t, :m, 'Replaced infeed guide rail', 'generic', 'WO-1001', "
            ":at, 'JAM', 'corrective', 'manual')"),
            {"t": tid, "m": filler.id, "at": datetime(2026, 11, 2, tzinfo=timezone.utc)})
    return {"line": line.id, "filler": filler.id, "press": press.id}


class Scripted:
    def __init__(self):
        self.calls = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        self.calls.append(messages[0].text)
        sources = ["loss", "wo:WO-1001"] if "[wo:WO-1001]" in messages[0].text else ["loss"]
        options = [{"category": "fix", "title": "Realign the infeed guide rails", "what": "Set the rail gap.",
                    "why": "Jams at the infeed; WO-1001 replaced the same rail.", "risks": [], "sources": sources},
                   {"category": "automation", "title": "Servo infeed", "what": "Servo infeed with format change.",
                    "why": "Repeated jams.", "risks": ["Long lead time"], "sources": ["loss"],
                    "labour_hours": [40, 60], "install_downtime_minutes": [240, 480]}]
        return LLMResponse(text=json.dumps({"options": options}), model="fake-model-1", usage=Usage(500, 100))


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import kpis, proposals

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(kpis.router, proposals.router)
    llm = Scripted()
    c.app.dependency_overrides[proposals.get_proposals_llm] = lambda: llm
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1],
                            scopes=frozenset({"plant:read", "plant:write", "ingest:write", "ai:use"}))
    return c, who, llm


def test_generate_edit_accept_work_order_and_rls(client, plant, tenants):
    c, who, llm = client
    r = c.post("/kpis/import", files={"file": ("stops.csv", (FIX / "mes_downtime_generic.csv").read_bytes(), "text/csv")})
    assert r.status_code == 200, r.text
    r = c.post(f"/lines/{plant['line']}/proposals/generate", json={"end": END, "days": 1, "max_losses": 2})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["ai_status"] == "ok" and len(b["items"]) == 4
    assert "[wo:WO-1001]" in llm.calls[0]                  # the real loader found the work order
    fix = b["items"][0]
    assert fix["loss"]["machine_name"] == "Filler PLC cell" and fix["loss"]["minutes"] == 25
    assert [s["id"] for s in fix["sources"]] == ["loss", "wo:WO-1001"]
    assert fix["inputs"]["value"]["rate_per_minute"] == 15 and fix["inputs"]["loss_minutes_per_week"] == 175
    pid = fix["id"]
    inputs = dict(fix["inputs"], parts_cost={"low": 500, "high": 800}, labour_hours={"low": 2, "high": 4},
                  labour_rate_per_hour=70)
    e = c.put(f"/proposals/{pid}/inputs", json=inputs).json()
    assert e["payback"]["one_time_cost"] == {"low": 640, "high": 1080}
    assert c.post(f"/proposals/{pid}/status", json={"status": "accepted"}).status_code == 200
    w = c.post(f"/proposals/{pid}/work-order").json()
    assert w["work_order_external_id"].startswith("PROP-")
    assert [h["to_status"] for h in c.get(f"/proposals/{pid}").json()["history"]] == ["draft", "accepted"]
    top = c.get("/proposals/top").json()
    assert top["proposal"]["id"] == pid

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=who.current.scopes)
    assert c.get(f"/proposals/{pid}").status_code == 404
    assert c.get(f"/lines/{plant['line']}/proposals").status_code == 404
    assert c.post(f"/lines/{plant['line']}/proposals/generate", json={"end": END}).status_code == 404
    assert c.get("/proposals/top").json()["proposal"] is None
