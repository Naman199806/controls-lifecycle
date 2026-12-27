"""E2E (brief 289): a shift ends -> the handover drafts itself from its stops, HMI alarms, work orders and fixes ->
the outgoing lead adds a spoken note and signs (frozen) -> the incoming lead sees it waiting, then acknowledges ->
the line's history finds it by a word in a note.

Real Postgres via STORE_TEST_DATABASE_URL (skips otherwise). Synthetic data only. No model writes anything here;
read-only toward the plant.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_shift_ends_draft_sign_acknowledge_history(engine, monkeypatch):
    from api.routes import carry, handover, incidents, machines, plants
    from store import alarm_events as ae
    from store import tenant_session
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    ana, raj = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        for u in (ana, raj):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        tid = conn.execute(text("insert into tenant (name) values ('Handover e2e') returning id")).scalar_one()
        for u, role in ((ana, "owner"), (raj, "member")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": u, "r": role})
    c, who = make_client(plants.router, machines.router, incidents.router, handover.router, carry.router)
    as_ana = principal(tenant=str(tid), user=str(ana), scopes=SCOPES)
    as_raj = principal(tenant=str(tid), user=str(raj), scopes=SCOPES)
    who.current = as_ana

    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(hours=8)
    at = lambda m: start + timedelta(minutes=m)  # noqa: E731

    # The line and what happened on it during the shift (synthetic).
    pid = c.post("/plants", json={"name": "Handover plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Filler"}).json()["id"]
    with engine.begin() as conn:
        for i, (why, a, b) in enumerate([("Bottle jam", 20, 50), ("Bottle jam", 90, 100), ("Label sensor", 200, 212),
                                         ("Starved", 300, 303), ("Cap feed", 330, 332)]):
            conn.execute(text("""insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at,
                                 ended_at, reason_text) values (:t, :l, :m, :k, :a, :b, :r)"""),
                         {"t": tid, "l": lid, "m": mid, "k": f"e2e-{uuid.uuid4().hex}-{i}", "a": at(a), "b": at(b), "r": why})
        conn.execute(text("insert into work_order (tenant_id, machine_id, opened_at, description) values (:t, :m, :a, 'Replace infeed cam')"),
                     {"t": tid, "m": mid, "a": at(10)})
    with tenant_session(engine, str(tid), str(ana)) as s:
        ae.save_events(s, uuid.UUID(mid), [
            ae.AlarmEventIn("evt-guard-open-1", "ignition", "guard2", "raised", at(40), text="Guard door open", area="Zone 2"),
            ae.AlarmEventIn("evt-glue-low-001", "ignition", "glue", "raised", at(41), text="Low glue level")])
    inc = c.post("/incidents", json={"title": "Capper fault", "machine_id": mid, "severity": 2,
                                     "started_at": at(400).isoformat()}).json()

    # Shift ends: the draft writes itself. Rules pick: still down, safety alarm, top losses, work order.
    r = c.post(f"/lines/{lid}/handovers", json={"shift_name": "Early", "start_at": start.isoformat(), "end_at": end.isoformat()})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [i["kind"] for i in d["items"]] == ["down", "safety", "loss", "loss", "loss", "work_order"]
    assert d["items"][0]["href"] == f"/incidents/{inc['id']}" and d["items"][1]["safety"]
    assert d["items"][2]["text"].startswith("Bottle jam: 40 min in 2 stops")
    assert "Low glue" not in str(d["items"]) and "No AI" in d["rule"]

    # The outgoing lead adds a spoken note (transcript) and signs; the content is then frozen.
    hid = d["id"]
    assert c.patch(f"/handovers/{hid}", json={"voice_note": "Watch the infeed cam, it chatters"}).status_code == 200
    assert c.put(f"/handover-carry/handover/{hid}", json={"safety": {"none": True}}).status_code == 200      # brief 359
    assert c.post(f"/handovers/{hid}/sign", json={"name": "Ana"}).json()["status"] == "signed"
    assert c.patch(f"/handovers/{hid}", json={"lead_note": "late edit"}).status_code == 409

    # The incoming lead sees it waiting, and acknowledges.
    who.current = as_raj
    w = c.get(f"/lines/{lid}/handovers/waiting").json()
    assert [(x["id"], x["overdue"]) for x in w] == [(hid, False)]
    assert c.get(f"/handovers/{hid}").json()["can_acknowledge"] is True
    ack = c.post(f"/handovers/{hid}/acknowledge", json={"name": "Raj"}).json()
    assert ack["status"] == "acknowledged" and ack["acknowledged_name"] == "Raj"
    assert c.get(f"/lines/{lid}/handovers/waiting").json() == []

    # History finds it by a word in the spoken note, and the text keeps the links.
    hits = c.get(f"/lines/{lid}/handovers", params={"q": "chatters"}).json()["items"]
    assert [h["id"] for h in hits] == [hid]
    assert f"/incidents/{inc['id']}" in c.get(f"/handovers/{hid}/text").json()["text"]
