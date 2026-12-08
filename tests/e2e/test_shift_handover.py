"""E2E (brief 93): MES exports + an incident -> the shift report builds itself -> lead edits and signs -> the next
lead acknowledges -> the morning meeting board shows SQDC, the top problem and the actions, shared with incidents.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise); scripted model, no network.
Synthetic data only. Read-only toward the plant: exports are imported, nothing is written back.

1. Plant -> line -> machines through the API; the line sets its shift calendar, plan and SQDC thresholds.
2. MES downtime and production exports are imported (brief 75, real parser and store).
3. Maintenance opens an incident on the filler during shift A and logs a handover note (brief 88).
4. After shift A ends the overview says the report is due; building it gives facts from fixed rules (output vs
   plan, OEE and top losses, stops, the incident and its handover note) and a five-line AI narrative where every
   line cites facts and invented numbers are dropped.
5. Ana (outgoing) reports zero safety events, edits the notes and signs; the report is frozen. Raj (incoming)
   acknowledges. The email-ready text carries the facts and the sign-off.
6. The meeting board shows four SQDC tiles, a 7-day trend, the filler jam as top problem; an action raised on it
   with a past due date shows overdue; the incident's action item joins the meeting list and closing it there
   closes it on the incident too.
"""
from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write", "ai:use", "ingest:write"})
UTC = timezone.utc


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.shift_report')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0028 existed
                files = [f for f in sorted(MIGRATIONS.glob("0*_*.sql")) if f.name[:4] >= "0028"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


class ShiftLLM:
    """Scripted, no network: cites the short fact ids it was shown; one line invents a number."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        p = messages[0].text
        self.prompts.append(p)
        facts = dict(re.findall(r"^\[(F\d+)\] \w+: (.*)$", p, re.M))
        out = next(k for k, v in facts.items() if v.startswith("Output"))
        loss = next(k for k, v in facts.items() if v.startswith("Top loss 1"))
        hand = next(k for k, v in facts.items() if v.startswith("Handover"))
        good = re.search(r"Output (\d+) good units of (\d+)", facts[out])
        lines = [{"text": f"Shift A made {good.group(1)} good units against {good.group(2)} planned.", "cites": [out]},
                 {"text": "OEE came in at 97%.", "cites": [out]},
                 {"text": "The infeed jam on the filler was the biggest loss.", "cites": [loss]},
                 {"text": "Raj takes over the jam: check the infeed cam first.", "cites": [hand]}]
        return LLMResponse(text=json.dumps({"lines": lines}), model="fake-shift-1", usage=Usage(600, 90))


def test_shift_report_signoff_and_morning_meeting(engine, monkeypatch):
    from api.routes import incidents, kpis, machines, plants, shifts
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    ana, raj = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        for u in (ana, raj):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        tid = conn.execute(text("insert into tenant (name) values ('Shift e2e') returning id")).scalar_one()
        for u, role in ((ana, "owner"), (raj, "member")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": u, "r": role})
    # until api.main registers shifts / incidents / kpis (see PR integration notes)
    c, who = make_client(plants.router, machines.router, kpis.router, incidents.router, shifts.router)
    llm = ShiftLLM()
    c.app.dependency_overrides[shifts.get_shift_llm] = lambda: llm
    as_ana = principal(tenant=str(tid), user=str(ana), scopes=SCOPES)
    as_raj = principal(tenant=str(tid), user=str(raj), scopes=SCOPES)
    who.current = as_ana
    now = "2026-11-30T15:00:00Z"

    # 1. Line, machines, calendar.
    pid = c.post("/plants", json={"name": "Akron bottling"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 1"}).json()["id"]
    filler = c.post(f"/lines/{lid}/machines", json={"name": "Filler PLC cell"}).json()["id"]
    cal = c.put(f"/lines/{lid}/shift-calendar", json={
        "tz": "UTC", "planned_output": 7500,
        "shifts": [{"name": "A", "start": "06:00", "end": "14:00"}, {"name": "B", "start": "14:00", "end": "22:00"},
                   {"name": "C", "start": "22:00", "end": "06:00"}],
        "thresholds": {"max_safety_events": 0, "max_scrap_rate": 0.02, "max_spec_flags": 0, "min_attainment": 0.95,
                       "max_unplanned_minutes": 45}})
    assert cal.status_code == 200, cal.text

    # 2. MES exports (read-only copies).
    stops = (FIXTURES / "mes_downtime_generic.csv").read_bytes()
    assert c.post("/kpis/import", files={"file": ("stops.csv", stops, "text/csv")}).json()["imported_rows"] == 4
    counts = (FIXTURES / "mes_production_generic.csv").read_bytes()
    imp = c.post("/kpis/import", files={"file": ("counts.csv", counts, "text/csv")}).json()
    assert imp["matched_rows"] >= 3

    # 3. An incident during shift A with a handover note.
    inc = c.post("/incidents", json={"title": "Filler stopped: infeed jam", "machine_id": filler, "severity": 2,
                                     "fault_code": "JAM", "started_at": "2026-11-30T06:40:00Z"}).json()
    note = c.post(f"/incidents/{inc['id']}/events", json={
        "kind": "handover", "text": "Jam cleared twice; check the infeed cam", "author_name": "Ana",
        "data": {"from": "Ana (A)", "to": "Raj (B)"}, "ts": "2026-11-30T13:45:00Z",
        "backdate_reason": "Logged after the shift meeting"})
    assert note.status_code == 201, note.text
    item = c.post(f"/incidents/{inc['id']}/actions", json={"kind": "corrective", "title": "Inspect infeed cam"}).json()

    # 4. The report is due after shift A; build it.
    ov = c.get(f"/lines/{lid}/shift", params={"now": now}).json()
    assert ov["needs_build"] and (ov["last_ended"]["name"], ov["current"]["name"]) == ("A", "B")
    rep = c.post(f"/lines/{lid}/shift-reports", json={}, params={"now": now})
    assert rep.status_code == 201, rep.text
    rep = rep.json()
    secs = {s["key"]: [f["text"] for f in s["facts"]] for s in rep["sections"]}
    assert secs["output"] == ["Output 7600 good units of 7500 planned (101.3%)"]
    assert any(t.startswith("Top loss 1: Filler PLC cell, Bottle jam at infeed, 25 min") for t in secs["oee"])
    assert any("Emergency stop, 12 min" in t for t in secs["stops"])
    assert any(t.startswith("Incident open: Filler stopped: infeed jam") for t in secs["incidents"])
    assert any("check the infeed cam" in t for t in secs["incidents"])
    assert any("Inspect infeed cam" in t for t in secs["actions"])
    tiles = {t["key"]: t["status"] for t in rep["tiles"]}
    assert tiles == {"safety": "no_data", "quality": "green", "delivery": "green", "cost": "green"}
    lines = [ln["text"] for ln in rep["narrative"]["lines"]]
    assert lines[0] == "Shift A made 7600 good units against 7500 planned." and len(lines) == 3
    assert any("97" in d for d in rep["narrative"]["dropped"])                  # invented number dropped
    assert all(ln["cite_labels"] for ln in rep["narrative"]["lines"])

    # 5. Outgoing lead edits and signs; incoming lead acknowledges.
    rid = rep["id"]
    e = c.patch(f"/shift-reports/{rid}", json={"safety_events": 0, "lead_notes": "Cam inspection is first job on B",
                                               "by_name": "Ana"}).json()
    assert {t["key"]: t["status"] for t in e["tiles"]}["safety"] == "green"
    signed = c.post(f"/shift-reports/{rid}/sign", json={"name": "Ana"}).json()
    assert signed["status"] == "signed"
    assert c.patch(f"/shift-reports/{rid}", json={"lead_notes": "changed"}).status_code == 409
    who.current = as_raj
    ack = c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "Raj"}).json()
    assert ack["status"] == "acknowledged"
    txt = ack["summary_text"]
    assert "Signed by Ana" in txt and "Acknowledged by Raj" in txt and "Output 7600 good units" in txt
    assert "AI suggestion" in txt and "Cam inspection is first job on B" in txt

    # 6. Morning meeting.
    board = c.get(f"/lines/{lid}/meeting", params={"now": now}).json()
    assert [t["key"] for t in board["tiles"]] == ["safety", "quality", "delivery", "cost"]
    assert len(board["trend"]) == 7 and board["trend"][-1]["statuses"]["safety"] == "green"
    top = board["problems"][0]
    assert (top["machine_name"], top["reason_code"], top["minutes"]) == ("Filler PLC cell", "JAM", 25)
    assert [a["id"] for a in board["incident_actions"]] == [item["id"]]
    today = datetime.fromisoformat(board["today"]).date()
    raised = c.post(f"/lines/{lid}/meeting-actions", json={
        "title": "Add infeed guide rail check to the start-up list", "category": "delivery", "owner_name": "Raj",
        "due_on": (today - timedelta(days=1)).isoformat(), "problem_key": top["key"]}).json()
    assert raised["state"] == "overdue"
    shared = c.post(f"/lines/{lid}/meeting-actions", json={"incident_action_id": item["id"], "owner_name": "Raj",
                                                          "category": "delivery"}).json()
    board = c.get(f"/lines/{lid}/meeting", params={"now": now}).json()
    assert board["problems"][0]["action"]["id"] == raised["id"] and board["overdue"] == 1
    assert board["incident_actions"] == []
    c.patch(f"/meeting-actions/{shared['id']}", json={"status": "done"})
    inc_items = c.get(f"/incidents/{inc['id']}/actions").json()["items"]
    assert [(a["id"], a["status"]) for a in inc_items] == [(item["id"], "done")]
    assert len(llm.prompts) == 1
