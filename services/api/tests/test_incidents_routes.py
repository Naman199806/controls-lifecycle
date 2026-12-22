"""Incident timeline routes (brief 88) on a real Postgres (migrations through 0025, RLS) with a scripted LLM.

Needs STORE_TEST_DATABASE_URL or a pgvector testcontainer; the DB scenarios skip otherwise. No network.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from parser.core import clean_image
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO / "db" / "migrations"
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
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0025 existed
                files = [MIGRATIONS / "0025_incidents.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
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


class SummaryLLM:
    """Scripted, no network: cites the short ids the prompt offers; one line invents a try and is dropped."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        p = messages[0].text
        self.prompts.append(p)
        ids = {line.split("]")[0][1:]: line for line in p.splitlines() if line.startswith("[E")}
        kind = lambda v: re.match(r"\[E\d+\] \S+ \S+ (\w+)", v).group(1)  # noqa: E731
        tried = next(k for k, v in ids.items() if kind(v) == "action")
        hand = next((k for k, v in ids.items() if kind(v) == "handover"), tried)
        body = {"sections": {
            "what_happened": [{"text": "Bottles fell at the infeed and the filler stopped.", "cites": ["E1"]}],
            "tried": [{"text": "Star wheel clutch reset: did not work.", "cites": [tried]},
                      {"text": "Replaced the PLC input card.", "cites": ["E1"]}],
            "current_state": [{"text": "Cam looks worn.", "cites": [hand]}],
            "next_step": [{"text": "Replace the infeed cam.", "cites": [hand]}]},
            "suggested_actions": [{"kind": "containment", "title": "100% check of caps until the cam is in",
                                   "cites": [hand]}]}
        return LLMResponse(text=json.dumps(body), model="fake-sum-1", usage=Usage(300, 60))


@pytest.fixture
def env(engine, monkeypatch):
    from fastapi.testclient import TestClient

    from api.core.settings import get_settings
    from api.routes import incidents
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(incidents.router)            # until main.py registers it (see PR notes)
    tid, uid = _tenant(engine, "Incident routes A")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    llm = SummaryLLM()
    c.app.dependency_overrides[incidents.get_incident_llm] = lambda: llm
    from store import lines, machines, plants, tenant_session

    with tenant_session(engine, tid, uid) as s:
        ln = lines.create(s, plants.create(s, "Plant I").id, "Filler line 1")
        m = machines.create(s, ln.id, "Filler 1", oem="Krones", model=f"Modulfill {uuid.uuid4().hex[:4]}")
    get_settings.cache_clear()
    yield type("Env", (), {"c": c, "who": who, "llm": llm, "tid": tid, "uid": uid, "machine": m, "line": ln,
                           "engine": engine, "principal": principal})


def test_open_log_handover_summary_actions_resolve_close(env):
    c, m = env.c, env.machine
    r = c.post("/incidents", json={"title": "Filler stopped: infeed jam", "machine_id": str(m.id), "severity": 1,
                                   "fault_code": "f-231"})
    assert r.status_code == 201, r.text
    inc = r.json()
    iid = inc["id"]
    assert (inc["status"], inc["fault_code"], inc["line_id"], inc["severity_label"]) == (
        "open", "F-231", str(env.line.id), "Line down")
    assert inc["links"]["fault_code"].startswith(f"/machines/{m.id}/troubleshoot")

    ev = lambda body: c.post(f"/incidents/{iid}/events", json=body)  # noqa: E731
    assert ev({"kind": "observation", "text": "Bottles falling at infeed", "author_name": "Ana"}).status_code == 201
    tried = ev({"kind": "action", "text": "Reset star wheel clutch", "result": "did_not_work"}).json()
    assert tried["result"] == "did_not_work" and tried["mine"] is True and tried["backdated"] is False
    late = ev({"kind": "note", "text": "Smoke seen earlier", "ts": (datetime.now(timezone.utc) - timedelta(hours=1)
                                                                  ).isoformat()})
    assert late.status_code == 422 and late.json()["error"]["code"] == "STORE_INVALID_INPUT"
    back = ev({"kind": "note", "text": "Smoke seen earlier", "backdate_reason": "Operator told me at 06:10",
               "ts": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}).json()
    assert back["backdated"] and back["backdate_reason"] == "Operator told me at 06:10"
    assert ev({"kind": "measurement", "text": "Air", "data": {"value": 4.2, "unit": "bar"}}).status_code == 201
    assert ev({"kind": "part_used", "data": {"catalog": "1756-if16/b", "qty": 1}}).status_code == 201
    assert ev({"kind": "handover", "text": "Where we are: cam looks worn. Next: replace cam.",
               "data": {"from": "Ana (day)", "to": "Raj (night)"}}).status_code == 201
    assert ev({"kind": "status_change", "text": "x"}).status_code == 422

    view = c.get(f"/incidents/{iid}").json()
    assert view["refresh_seconds"] == 10
    assert view["handover"]["data"]["to"] == "Raj (night)"
    assert [e["kind"] for e in view["events"]][0] == "note"                       # backdated sorts first
    assert view["events"][0]["backdated"] is True
    assert view["parts"][0]["catalog"] == "1756-IF16" and view["parts"][0]["on_shelf"] == 0
    assert view["tries"]["did_not_work"] == 1 and len(view["people"]) == 1
    assert view["people"][0]["name"] == "Ana" and view["people"][0]["is_you"]
    assert view["downtime_seconds"] >= 0 and view["status"] == "open"
    only = c.get(f"/incidents/{iid}", params={"kinds": "action,check"}).json()["events"]
    assert [e["kind"] for e in only] == ["action"]

    # AI summary: cited lines only; the invented try is dropped; suggested items are not created until confirmed.
    g = c.post(f"/incidents/{iid}/summary/generate").json()
    assert g["ai_status"] == "ok" and g["summary"]["origin"] == "ai"
    tried_lines = g["summary"]["body"]["sections"][1]["lines"]
    assert [ln["text"] for ln in tried_lines] == ["Star wheel clutch reset: did not work."]
    assert tried_lines[0]["cites"] == [tried["id"]]
    assert any("not in the log" in d for d in g["summary"]["body"]["dropped"])
    assert g["summary"]["label"].startswith("AI suggestion")
    assert c.get(f"/incidents/{iid}/actions").json()["items"] == []
    sugg = g["summary"]["body"]["suggested_actions"][0]
    act = c.post(f"/incidents/{iid}/actions", json={"kind": sugg["kind"], "title": sugg["title"],
                                                    "source_event_id": sugg["cites"][0]}).json()
    assert act["status"] == "open" and act["kind"] == "containment"

    edited = c.put(f"/incidents/{iid}/summary", json={"text": "Infeed jam; cam worn; replacing cam."}).json()
    assert edited["origin"] == "person"
    versions = c.get(f"/incidents/{iid}/summary/versions").json()["items"]
    assert [v["origin"] for v in versions] == ["ai", "person"]

    # Close-out rules.
    assert c.post(f"/incidents/{iid}/status", json={"status": "resolved"}).status_code == 422
    res = c.post(f"/incidents/{iid}/status", json={"status": "resolved", "fix_text": "Replaced the worn infeed cam"})
    assert res.status_code == 200, res.text
    assert res.json()["incident"]["status"] == "resolved" and res.json()["summary_status"] == "ok"
    assert len(env.llm.prompts) == 2 and "Replaced the worn infeed cam" in env.llm.prompts[1]
    blocked = c.post(f"/incidents/{iid}/status", json={"status": "closed"})
    assert blocked.status_code == 409 and "containment" in blocked.json()["error"]["message"]
    assert c.get(f"/incidents/{iid}").json()["close_blockers"] == [act["id"]]
    closed = c.post(f"/incidents/{iid}/status", json={"status": "closed",
                                                       "defer": [{"action_id": act["id"], "reason": "Cam on order"}]})
    assert closed.status_code == 200 and closed.json()["incident"]["status"] == "closed"
    assert c.get(f"/incidents/{iid}/actions").json()["items"][0]["deferred_reason"] == "Cam on order"


def test_prefill_from_live_fault_and_downtime_and_seen_before(env):
    c, m, engine = env.c, env.machine, env.engine
    from store import tenant_session

    since = datetime.now(timezone.utc) - timedelta(minutes=12)
    with tenant_session(engine, env.tid, env.uid) as s:
        s.conn.execute(text(
            "insert into live_source (id, tenant_id, kind, machine_id, state, state_since, state_reason_code, "
            "state_reason_text, last_seen) values (gen_random_uuid(), :t, 'mqtt', :m, 'faulted', :since, 'F-231', 'Infeed jam', now())"),
            {"t": env.tid, "m": m.id, "since": since})
        dt = s.conn.execute(text(
            "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
            "reason_code, reason_text) values (:t, :l, :m, :k, :st, :en, 'JAM', 'Bottle jam') returning id"),
            {"t": env.tid, "l": env.line.id, "m": m.id, "k": uuid.uuid4().hex, "st": since,
             "en": since + timedelta(minutes=5)}).scalar_one()
    p = c.get("/incidents/prefill", params={"machine_id": str(m.id), "source": "live"}).json()
    assert (p["fault_code"], p["machine_name"], p["source"]) == ("F-231", "Filler 1", "live")
    assert abs(datetime.fromisoformat(p["started_at"]) - since).total_seconds() < 1
    assert "Infeed jam" in p["title"]
    d = c.get("/incidents/prefill", params={"downtime_event_id": str(dt)}).json()
    assert (d["fault_code"], d["machine_id"], d["source"]) == ("JAM", str(m.id), "downtime")
    assert c.get("/incidents/prefill").json()["source"] == "blank"

    # A resolved incident becomes knowledge: "Seen before" on the next one, and searchable.
    old = c.post("/incidents", json={"title": "Infeed jam", "machine_id": str(m.id), "fault_code": "F-231"}).json()
    c.post(f"/incidents/{old['id']}/events", json={"kind": "observation", "text": "Worn cam on star wheel"})
    c.post(f"/incidents/{old['id']}/status", json={"status": "resolved", "fix_text": "Replaced the infeed cam"})
    new = c.post("/incidents", json={"title": "Jam again", "machine_id": str(m.id), "fault_code": "F231"}).json()
    seen = c.get(f"/incidents/{new['id']}/similar").json()["items"]
    assert seen[0]["incident"]["id"] == old["id"] and seen[0]["incident"]["fix_text"] == "Replaced the infeed cam"
    assert "Same machine" in seen[0]["reasons"]
    again = c.get("/incidents/prefill", params={"machine_id": str(m.id), "fault_code": "F-231"}).json()
    assert again["seen_before"][0]["incident"]["id"] == old["id"]
    found = c.get("/incidents/search", params={"q": "worn cam"}).json()["items"]
    assert old["id"] in [x["incident"]["id"] for x in found]
    listed = c.get("/incidents", params={"status": "open", "machine_id": str(m.id)}).json()["items"]
    assert new["id"] in [x["id"] for x in listed] and old["id"] not in [x["id"] for x in listed]


def test_action_items_dashboard_and_work_order(env):
    c, m = env.c, env.machine
    iid = c.post("/incidents", json={"title": "Capper torque low", "machine_id": str(m.id)}).json()["id"]
    a = c.post(f"/incidents/{iid}/actions", json={"kind": "corrective", "title": "Replace capper clutch",
                                                  "due_on": "2026-12-20"}).json()
    assert c.post(f"/incidents/{iid}/actions", json={"kind": "later", "title": "x"}).status_code == 422
    dash = c.get("/incidents/actions/open", params={"machine_id": str(m.id)}).json()["items"]
    assert [x["id"] for x in dash] == [a["id"]] and dash[0]["incident_href"] == f"/incidents/{iid}"
    wo = c.post(f"/incident-actions/{a['id']}/work-order").json()
    assert wo["work_order_external_id"].startswith("INC-")
    done = c.patch(f"/incident-actions/{a['id']}", json={"status": "done"}).json()
    assert done["status"] == "done" and done["done_at"]
    assert c.get("/incidents/actions/open", params={"machine_id": str(m.id)}).json()["items"] == []


def test_tenant_isolation_and_no_ai(env):
    c, who = env.c, env.who
    iid = c.post("/incidents", json={"title": "Private"}).json()["id"]
    other = _tenant(env.engine, "Incident routes B")
    who.current = env.principal(tenant=other[0], user=other[1], scopes=SCOPES)
    assert c.get(f"/incidents/{iid}").status_code == 404
    assert c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "x"}).status_code == 404
    who.current = env.principal(tenant=env.tid, user=env.uid, scopes=SCOPES)
    from api.routes import incidents

    c.app.dependency_overrides[incidents.get_incident_llm] = lambda: None
    c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "Only a note"})
    g = c.post(f"/incidents/{iid}/summary/generate").json()
    assert g["ai_status"] == "not_configured" and g["summary"] is None
    res = c.post(f"/incidents/{iid}/status", json={"status": "resolved", "fix_text": "Reset"}).json()
    assert res["incident"]["status"] == "resolved" and res["summary_status"] == "not_configured"


def test_photo_upload_is_an_event_and_served_back_to_the_tenant_only(env, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents

    configure_documents(LocalDocumentStore(str(tmp_path)))
    try:
        c, who = env.c, env.who
        iid = c.post("/incidents", json={"title": "Guard door sensor"}).json()["id"]
        png = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused
        r = c.post(f"/incidents/{iid}/photos", files={"file": ("door.png", png, "image/png")},
                   data={"caption": "Sensor bracket bent", "author_name": "Ana"})
        assert r.status_code == 201, r.text
        ev = r.json()
        assert (ev["kind"], ev["text"], ev["data"]["media_type"], ev["author_name"]) == (
            "photo", "Sensor bracket bent", "image/png", "Ana")
        got = c.get(f"/incidents/{iid}/photos/{ev['id']}")
        assert got.status_code == 200 and got.content == clean_image(png) and got.headers["content-type"] == "image/png"
        bad = c.post(f"/incidents/{iid}/photos", files={"file": ("x.png", b"<svg/>", "image/png")})
        assert bad.status_code == 422
        other = _tenant(env.engine, "Incident photos B")
        who.current = env.principal(tenant=other[0], user=other[1], scopes=SCOPES)
        assert c.get(f"/incidents/{iid}/photos/{ev['id']}").status_code == 404
        assert c.post(f"/incidents/{iid}/photos", files={"file": ("door.png", png, "image/png")}).status_code == 404
    finally:
        configure_documents(None)
