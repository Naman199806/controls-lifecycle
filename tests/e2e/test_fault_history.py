"""E2E (brief 242): fault knowledge that compounds, on the server.

A drive faults F004 on Line 1's Mixer drive; Ana closes the ticket with a fix (cause, what fixed it, parts). Weeks later the
same fault shows on the same machine, on another machine of the same model, and as alarm text only: "last time" shows each past
fix with why it matched, best rule first and at most three. A fix on a restricted ticket is not shown to someone who cannot
open it; another tenant sees none of it. Skipping the question is counted. The repeat view lists the fault that came back inside
30 days and whether the last fix held. The AI explains the matched fixes, citing them, through FakeLLM; it never ranks.

Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
WRITE = frozenset({"plant:read", "plant:write", "ai:use"})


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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_last_time_close_with_fix_repeat_view_and_explain(engine, monkeypatch):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import fault_history, tickets

    people: dict[str, str] = {}
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E faults') returning id")).scalar_one())
        other_tenant = str(conn.execute(text("insert into tenant (name) values ('E2E faults other') returning id")).scalar_one())
        for key, role, t in (("maria", "owner", tenant), ("ana", "member", tenant), ("wes", "member", tenant), ("zed", "owner", other_tenant)):
            uid = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": t, "u": uid, "r": role})
            people[key] = uid
    with tenant_session(engine, tenant, people["maria"]) as s:
        plant = str(plants.create(s, "Plant 1").id)
        line = str(lines.create(s, plant, "Line 1").id)
        mixer = str(machines.create(s, uuid.UUID(line), "Mixer drive", model="PowerFlex 755").id)
        twin = str(machines.create(s, uuid.UUID(line), "Pump drive", model="PowerFlex 755").id)
        other = str(machines.create(s, uuid.UUID(line), "Labeler", model="Sato CL4").id)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(tickets.router, fault_history.router)

    def as_(key, tenant_id=tenant):
        who.current = principal(tenant=tenant_id, user=people[key], scopes=WRITE)
        return c

    me = {"user_id": people["maria"], "name": "Maria"}

    def make(title, machine, **extra):
        r = as_("maria").post(f"/plants/{plant}/tickets", json={"title": title, "your_name": "Maria", "owner": me, "line_id": line,
                                                               "machine_id": machine, "auto_route": False, **extra})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def close(tid, reason="fixed", by="ana"):
        r = as_(by).post(f"/tickets/{tid}/status", json={"your_name": by.title(), "status": "done", "close_reason": reason})
        assert r.status_code == 200, r.text

    def fix(tid, by="ana", **kw):
        body = {"your_name": by.title(), "cause": "Fan seized", "fix_text": "Replaced the heatsink fan", "parts": ["22-FAN1"], "minutes": 45, **kw}
        r = as_(by).put(f"/tickets/{tid}/fault-fix", json=body)
        assert r.status_code == 200, r.text
        return r.json()

    # Close with a fix: the fields come prefilled from the ticket, and only a ticket closed as fixed can carry one.
    first = make("Mixer drive F004", mixer, fault_code="F004", stop_minutes=50, cause="Overtemperature", description="")
    assert as_("ana").put(f"/tickets/{first}/fault-fix", json={"your_name": "Ana", "cause": "x"}).status_code == 409   # still open
    assert as_("ana").post(f"/tickets/{first}/comments", json={"your_name": "Ana", "text": "Fan was seized, swapped it"}).status_code == 201
    close(first)
    pre = as_("ana").get(f"/tickets/{first}/fault-fix").json()
    assert pre["answered"] is None and pre["cause"] == "Overtemperature" and pre["minutes"] == 50 and "swapped" in pre["fix_text"]
    assert as_("ana").put(f"/tickets/{first}/fault-fix", json={"your_name": "Ana"}).status_code == 422                   # empty
    assert fix(first, cause="Fan seized")["answered"] == "fixed"

    # The same fault elsewhere: another drive of the same model, and a different machine with only alarm text.
    sister = make("Pump drive F-004", twin, fault_code="F-004")
    close(sister)
    fix(sister, cause="Dust in heatsink", fix_text="Blew out the heatsink", parts=[], minutes=20)
    alarm_only = make("Labeler low air", other)
    assert as_("maria").post(f"/tickets/{alarm_only}/links", json={"your_name": "Maria", "kind": "related", "target": "alarm", "ref": "A12",
                                                                  "label": "Low air pressure"}).status_code == 201
    close(alarm_only)
    fix(alarm_only, cause="Regulator drift", fix_text="Reset the regulator to 6 bar", parts=["Regulator"], minutes=15)
    skipped = make("Mixer drive F004 again", mixer, fault_code="F004")
    close(skipped)
    assert as_("ana").post(f"/tickets/{skipped}/fault-fix/skip", json={"your_name": "Ana"}).json()["answered"] == "skipped"
    # a later skip never wipes an answer already given
    assert as_("ana").post(f"/tickets/{first}/fault-fix/skip", json={"your_name": "Ana"}).json()["answered"] == "fixed"
    secret = make("Restricted F004", mixer, fault_code="F004", restricted=True)
    close(secret, by="maria")
    fix(secret, by="maria", cause="Wiring", fix_text="Reterminated U/V/W")

    # "Last time" on a new ticket for the mixer drive: same machine first, then the same model, with why; never the ticket itself.
    now = make("Mixer drive F004 third time", mixer, fault_code="F004")
    got = as_("ana").get("/fault-history/last-time", params={"ticket_id": now}).json()
    assert [(i["ticket_id"], i["rule"]) for i in got["items"]] == [(first, "machine_code"), (sister, "model_code")], got
    top = got["items"][0]
    assert top["why"] == "Same machine, same fault code F004" and top["cause"] == "Fan seized" and top["parts"] == ["22-FAN1"]
    assert top["minutes"] == 45 and top["fixed_by"] == "Ana" and top["href"] == f"/tickets/{first}"
    assert got["items"][1]["why"].startswith("Same model (PowerFlex 755)")
    # the restricted ticket's fix is Maria's to see, not Wes's
    assert secret in [i["ticket_id"] for i in as_("maria").get("/fault-history/last-time", params={"ticket_id": now}).json()["items"]]
    assert secret not in [i["ticket_id"] for i in as_("wes").get("/fault-history/last-time", params={"ticket_id": now}).json()["items"]]
    # another tenant sees none of it
    assert as_("zed", other_tenant).get("/fault-history/last-time", params={"fault_code": "F004"}).json()["items"] == []
    # a machine page uses the machine's latest named fault; alarm text alone matches too; no fault means no match
    assert [i["ticket_id"] for i in as_("ana").get("/fault-history/last-time", params={"machine_id": mixer}).json()["items"]][:2] == [first, sister]
    by_alarm = as_("ana").get("/fault-history/last-time", params={"alarm_text": "low  air-pressure"}).json()["items"]
    assert [(i["ticket_id"], i["rule"]) for i in by_alarm] == [(alarm_only, "alarm_text")]
    assert as_("ana").get("/fault-history/last-time", params={"machine_id": twin, "fault_code": "E99"}).json()["items"] == []
    # at most three
    for n in range(3):
        extra = make(f"Mixer F004 old {n}", mixer, fault_code="F004")
        close(extra)
        fix(extra, cause=f"Cause {n}")
    assert len(as_("maria").get("/fault-history/last-time", params={"ticket_id": now}).json()["items"]) == 3

    # Skipping is counted.
    stats = as_("maria").get(f"/plants/{plant}/fault-fix-stats").json()
    assert stats["skipped"] == 1 and stats["written"] >= 5 and stats["closed"] == stats["written"] + stats["skipped"] + stats["not_asked"]

    # AI explains the fixes, citing them; a line that ranks is dropped.
    items = as_("ana").get("/fault-history/last-time", params={"ticket_id": now}).json()["items"]
    reply = {"lines": [{"text": "Ana replaced the heatsink fan in 45 minutes.", "cites": ["F1"]}, {"text": "The fan is the most likely cause.", "cites": ["F1"]}]}
    llm = FakeLLM([LLMResponse(text=json.dumps(reply), model="fake-1", usage=Usage(10, 5))])
    c.app.dependency_overrides[fault_history.get_fault_history_llm] = lambda: llm
    out = as_("ana").post("/fault-history/explain", json={"ticket_id": now}).json()
    assert out["ai_status"] == "ok" and [ln["text"] for ln in out["lines"]] == ["Ana replaced the heatsink fan in 45 minutes."]
    assert out["lines"][0]["cites"] == [items[0]["id"]]
    c.app.dependency_overrides[fault_history.get_fault_history_llm] = lambda: None
    assert as_("ana").post("/fault-history/explain", json={"ticket_id": now}).json()["ai_status"] == "not_configured"

    # Repeat view: the mixer's F004 came back inside 30 days of its fix. Today's tickets are all minutes apart, so the fault is a repeat.
    rep = as_("maria").get(f"/lines/{line}/repeat-faults").json()
    mixer_rep = [r for r in rep["items"] if r["machine_id"] == mixer and r["fault_code"] in ("F004",)]
    assert mixer_rep and mixer_rep[0]["recurrences"] >= 2 and mixer_rep[0]["last_fix"] in ("watching", "unfixed")
    assert rep["repeat_faults"] == len(rep["items"]) and rep["window_days"] == 30
    assert as_("zed", other_tenant).get(f"/lines/{line}/repeat-faults").json()["items"] == []
