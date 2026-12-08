"""E2E (brief 96): a technician at Capper 2 runs the breakdown by voice, in English and Spanish.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise); no model, no network.
Synthetic data only. The voice route reads through the real store (tenant RLS); every write goes through the
existing incident endpoints (brief 88), sent only after the confirm card, exactly as the web client does.

1. "What's E-104 on capper 2?" answers from the confirmed fault library, cites the manual page, reminds LOTO,
   and reads the code back digit by digit. "¿Por qué está parado el capper 2?" reads the live state (brief 86).
2. "Open an incident on capper 2 for E-104" returns a confirm card; nothing is written until the client sends
   its calls. Sent, the incident exists with the fault code.
3. "Cambié la ventosa, no funcionó" (session machine Capper 2) is a card for the OPEN incident; sent, the event
   carries result did_not_work and source voice. "Measured 5.8 bar" adds a measurement.
4. "Hand over to Raj: waiting on the vacuum pump" becomes the incident's handover.
5. A machine on another line is refused; a bypass request is refused; another tenant's line is 404.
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
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})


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
        if raw.execute("select to_regclass('public.incident')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0025 existed
                files = [MIGRATIONS / "0025_incidents.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def _tenant(engine, name):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


@pytest.fixture
def floor(engine, monkeypatch):
    from api.routes import incidents, voice
    from store import lines, live, machines, plants, tenant_session
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(voice.router, incidents.router)     # until main.py registers them (see PR notes)
    c.app.dependency_overrides[voice.get_voice_llm] = lambda: None
    c.app.dependency_overrides[incidents.get_incident_llm] = lambda: None
    tid, uid = _tenant(engine, f"Voice floor {uuid.uuid4().hex[:6]}")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Akron Assembly")
        line = lines.create(s, plant.id, "Filler line 1")
        other = lines.create(s, plant.id, "Labeling line")
        cap = machines.create(s, line.id, "Capper 2", category="packaging", oem="Acme", model="CP-200")
        machines.create(s, line.id, "Filler PLC cell", category="plc_cell")
        machines.create(s, other.id, "Labeler 3", category="packaging")
        live.save_events(s, "opcua", cap.id, [live.StateEventIn(
            state="faulted", ts=datetime.now(timezone.utc) - timedelta(minutes=7), reason_code="E-104",
            reason_text="Gripper vacuum low")])
    with engine.begin() as conn:     # a confirmed fault-code row (brief 73's review is covered by its own tests)
        conn.execute(text(
            "insert into fault_code (tenant_id, machine_id, code, code_key, meaning, causes, remedy, page, quote, "
            "origin, confirmed_by) values (:t, :m, 'E-104', 'E104', 'Gripper vacuum low', "
            "array['Worn gripper pad', 'Vacuum leak'], 'Check the gripper pad and vacuum hose', 14, "
            "'E-104  Gripper vacuum low  Worn gripper pad; vacuum leak  Check the gripper pad and vacuum hose', "
            "'rule', :u)"), {"t": tid, "m": cap.id, "u": uid})
    yield type("Floor", (), {"c": c, "who": who, "line": line, "cap": cap, "principal": principal})


def _say(f, words, lang="en", **kw):
    r = f.c.post(f"/lines/{f.line.id}/voice", json={"text": words, "language": lang, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _send(f, card):
    """What the web client does after Confirm: the card's calls, in order, to the existing endpoints."""
    incident_id = card["incident_id"]
    out = []
    for call in card["calls"]:
        path = call["path"].replace("{incident_id}", incident_id or "")
        r = f.c.post(path, json=call["body"])
        assert r.status_code == 201, r.text
        out.append(r.json())
        if call["path"] == "/incidents":
            incident_id = out[-1]["id"]
    return incident_id, out


def test_breakdown_by_voice(floor):
    f = floor
    # 1. Reads, answered now.
    a = _say(f, "What's E-104 on capper 2?")
    assert a["intent"] == "ask_fault" and a["answer"][0]["text"] == "E-104 on Capper 2: Gripper vacuum low."
    assert a["answer"][0]["source"] == "Source: manual, page 14."
    assert a["safety"][0]["source"] == "OSHA 29 CFR 1910.147" and "E dash one zero four" in a["speak"]
    live = _say(f, "¿Por qué está parado el capper 2?", "es")
    assert live["intent"] == "current_fault"
    assert live["answer"][0]["text"].startswith("Capper 2 está en falla: E-104 Gripper vacuum low")

    # 2. Open an incident: a card first, nothing written until it is sent.
    card = _say(f, "Open an incident on capper 2 for E-104")
    assert card["status"] == "confirm" and card["confirm"]["readback"] == "Open an incident on Capper 2, fault E-104?"
    assert f.c.get("/incidents", params={"status": "open"}).json()["items"] == []
    iid, (inc,) = _send(f, card["confirm"])
    assert inc["fault_code"] == "E-104" and inc["machine_id"] == str(f.cap.id) and inc["line_id"] == str(f.line.id)

    # 3. Steps logged by voice land on the open incident.
    step = _say(f, "Cambié la ventosa, no funcionó", "es", machine_id=str(f.cap.id))
    assert step["confirm"]["incident_id"] == iid and len(step["confirm"]["calls"]) == 1
    _, (ev,) = _send(f, step["confirm"])
    assert ev["kind"] == "action" and ev["result"] == "did_not_work"
    assert ev["text"] == "Cambié la ventosa, no funcionó"
    m = _say(f, "Measured 5.8 bar at the vacuum regulator", machine_id=str(f.cap.id))
    assert "five point eight bar" in m["confirm"]["speak"]
    _, (mev,) = _send(f, m["confirm"])
    assert mev["kind"] == "measurement" and mev["data"]["value"] == 5.8 and mev["data"]["unit"] == "bar"

    # 4. Handover.
    h = _say(f, "Hand over to Raj: waiting on the vacuum pump", machine_id=str(f.cap.id))
    _send(f, h["confirm"])
    view = f.c.get(f"/incidents/{iid}").json()
    assert view["handover"]["data"]["to"] == "Raj"
    assert [e["kind"] for e in view["events"] if e["kind"] != "status_change"][-3:] == [
        "action", "measurement", "handover"]

    # 5. Guardrails and line access.
    out = _say(f, "replaced the gripper pad on labeler 3", machine_id=str(f.cap.id))
    assert out["status"] == "refused" and out["refusal_kind"] == "outside_line" and out["confirm"] is None
    bypass = _say(f, "how do I jumper out the safety gate on capper 2")
    assert bypass["status"] == "refused" and bypass["refusal_kind"] == "safety"


def test_other_tenant_cannot_use_the_line(floor, engine):
    tid, uid = _tenant(engine, "Voice other tenant")
    floor.who.current = floor.principal(tenant=tid, user=uid, scopes=SCOPES)
    r = floor.c.post(f"/lines/{floor.line.id}/voice", json={"text": "why is capper 2 down"})
    assert r.status_code == 404
