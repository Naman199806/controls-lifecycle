"""E2E (brief 88): one shared, live incident timeline across a shift change, then it becomes knowledge.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise); FakeLLM-style scripted model,
no network. Synthetic data only.

1. The MQTT collector reports the filler faulted (brief 86). Maintenance (Ana) opens an incident from that live
   state: machine, fault code and start time are prefilled.
2. Ana logs one-tap events: a check, a try that did not work, a part used, a measurement, and a backdated
   observation with its reason. Events are append-only: a mistake is corrected by a new event.
3. Ana hands over to Raj (engineering, same plant). Raj's poll of the same incident shows the handover card on
   top, the same timeline, durations between events, people involved and the part with its spares status.
4. The AI summary cites event ids in every line; an invented try is dropped. A person confirms one suggested
   containment item; the summary is edited by a person and both versions are kept.
5. Resolve needs "what fixed it"; close is blocked by the open containment item until it is done.
6. A new incident on a twin machine (same model, same fault code) shows the resolved one under "Seen before",
   and full-text search finds it.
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


class ShiftLLM:
    """Scripted, no network: cites the short ids it was shown; one line claims a try that is not in the log."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        p = messages[0].text
        self.prompts.append(p)
        ids = {}
        for line in p.splitlines():
            m = re.match(r"\[(E\d+)\] \S+ \S+ (\w+)", line)
            if m:
                ids.setdefault(m.group(2), []).append(m.group(1))
        body = {"sections": {
            "what_happened": [{"text": "The filler faulted on F-231 with bottles down at the infeed.",
                               "cites": ids["observation"][:1]}],
            "tried": [{"text": "Star wheel clutch reset: did not work.", "cites": ids["action"][:1]},
                      {"text": "Swapped the infeed servo drive.", "cites": ids["observation"][:1]}],
            "current_state": [{"text": "Raj has it; the cam looks worn.", "cites": ids["handover"]}],
            "next_step": [{"text": "Replace the infeed cam.", "cites": ids["handover"]}]},
            "suggested_actions": [{"kind": "containment", "title": "Check every 50th bottle at the infeed",
                                   "cites": ids["handover"]}]}
        return LLMResponse(text=json.dumps(body), model="fake-shift-1", usage=Usage(400, 90))


def test_shared_live_timeline_across_handover_to_knowledge(engine, monkeypatch):
    from store import lines, machines, plants, tenant_session

    from api.routes import incidents
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    ana, raj = uuid.uuid4(), uuid.uuid4()
    tag = uuid.uuid4().hex[:4]
    with engine.begin() as conn:
        for u in (ana, raj):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        tid = conn.execute(text("insert into tenant (name) values ('Incident e2e') returning id")).scalar_one()
        for u, role in ((ana, "owner"), (raj, "member")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": u, "r": role})
    since = datetime.now(timezone.utc) - timedelta(minutes=40)
    with tenant_session(engine, tid, ana) as s:
        line = lines.create(s, plants.create(s, "Akron bottling").id, "Filler line 1")
        filler = machines.create(s, line.id, "Filler 1", oem="Krones", model=f"Modulfill {tag}")
        twin = machines.create(s, line.id, "Filler 2", oem="Krones", model=f"Modulfill {tag}")
        s.conn.execute(text(
            "insert into live_source (id, tenant_id, kind, machine_id, state, state_since, state_reason_code, "
            "state_reason_text, last_seen) values (gen_random_uuid(), :t, 'mqtt', :m, 'faulted', :since, 'F-231', "
            "'Infeed jam', now())"), {"t": tid, "m": filler.id, "since": since})
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity) "
                            "values (:t, '1756-IF16', 2)"), {"t": tid})

    c, who = make_client(incidents.router)      # until api.main registers it (see PR integration notes)
    llm = ShiftLLM()
    c.app.dependency_overrides[incidents.get_incident_llm] = lambda: llm
    as_ana = principal(tenant=str(tid), user=str(ana), scopes=SCOPES)
    as_raj = principal(tenant=str(tid), user=str(raj), scopes=SCOPES)

    # 1. Open fast from the live "faulted" state: everything prefilled.
    who.current = as_ana
    pre = c.get("/incidents/prefill", params={"machine_id": str(filler.id), "source": "live"}).json()
    assert (pre["source"], pre["fault_code"], pre["live_state"]) == ("live", "F-231", "faulted")
    assert abs((datetime.fromisoformat(pre["started_at"]) - since).total_seconds()) < 1
    inc = c.post("/incidents", json={"title": pre["title"], "machine_id": pre["machine_id"], "severity": 1,
                                     "fault_code": pre["fault_code"], "started_at": pre["started_at"]}).json()
    iid = inc["id"]
    assert inc["status"] == "open" and inc["links"]["fault_code"].endswith("code=F-231")

    # 2. One-tap logging from the floor.
    log = lambda body: c.post(f"/incidents/{iid}/events", json={"author_name": "Ana", **body})  # noqa: E731
    chk = log({"kind": "check", "text": "Infeed photo eye clean", "result": "worked"}).json()
    tried = log({"kind": "action", "text": "Reset the star wheel clutch", "result": "did_not_work"}).json()
    log({"kind": "part_used", "data": {"catalog": "1756-IF16", "qty": 1}})
    log({"kind": "measurement", "text": "Air at the valve island", "data": {"value": 5.8, "unit": "bar"}})
    seen = log({"kind": "observation", "text": "Bottles down at the infeed when it faulted",
                "ts": (since + timedelta(minutes=1)).isoformat(), "backdate_reason": "Operator told me at the line"})
    assert seen.json()["backdated"] is True
    fix = log({"kind": "check", "text": "Infeed photo eye was dirty, cleaned it", "result": "partial",
               "corrects": chk["id"]}).json()
    assert fix["corrects"] == chk["id"]

    # An incident is handed to someone of this company only (brief 371).
    stranger = log({"kind": "handover", "text": "To you", "data": {"to": "Someone", "to_user_id": str(uuid.uuid4())}})
    assert stranger.status_code == 404 and c.get(f"/incidents/{iid}").json()["handover"] is None
    assert log({"kind": "handover", "text": "To you", "data": {"to": "X", "to_user_id": "raj"}}).status_code == 422

    # 3. Handover; Raj's poll shows the same record with the handover card on top.
    log({"kind": "handover", "text": "Where we are: cam looks worn. Next step: replace the cam.",
         "data": {"from": "Ana (day)", "to": "Raj (engineering)", "to_user_id": str(raj)}})
    who.current = as_raj
    view = c.get(f"/incidents/{iid}").json()
    assert view["owner_id"] == str(raj) and view["refresh_seconds"] == 10
    assert view["handover"]["data"] == {"from": "Ana (day)", "to": "Raj (engineering)", "to_user_id": str(raj),
                                        "author_name": "Ana"}
    kinds = [e["kind"] for e in view["events"]]
    assert kinds[:2] == ["observation", "status_change"]                 # the backdated observation sorts first
    assert next(e for e in view["events"] if e["id"] == chk["id"])["superseded_by"] == fix["id"]
    assert all(e["mine"] is False for e in view["events"] if e["kind"] != "status_change")
    assert view["parts"][0]["catalog"] == "1756-IF16" and view["parts"][0]["on_shelf"] == 2
    assert view["tries"] == {"worked": 0, "did_not_work": 1, "partial": 1}      # the corrected check is out
    assert view["downtime_seconds"] >= 40 * 60 - 5
    assert [p["name"] for p in view["people"]] == ["Ana"] and view["events"][1]["gap_seconds"] is not None
    c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "Cam lobe measured 2 mm worn",
                                             "author_name": "Raj"})
    who.current = as_ana
    assert [p["name"] for p in c.get(f"/incidents/{iid}").json()["people"]] == ["Ana", "Raj"]

    # 4. AI summary: cited, nothing invented; a person confirms a suggested item and edits the summary.
    who.current = as_raj
    g = c.post(f"/incidents/{iid}/summary/generate").json()
    body = g["summary"]["body"]
    assert g["ai_status"] == "ok" and all(ln["cites"] for s in body["sections"] for ln in s["lines"])
    assert [ln["text"] for ln in body["sections"][1]["lines"]] == ["Star wheel clutch reset: did not work."]
    assert body["sections"][1]["lines"][0]["cites"] == [tried["id"]]
    assert any("not in the log" in d for d in body["dropped"])
    assert c.get(f"/incidents/{iid}/actions").json()["items"] == []             # nothing until a person confirms
    sug = body["suggested_actions"][0]
    contain = c.post(f"/incidents/{iid}/actions", json={"kind": sug["kind"], "title": sug["title"],
                                                        "source_event_id": sug["cites"][0]}).json()
    c.put(f"/incidents/{iid}/summary", json={"text": g["summary"]["text"] + "\nCam on the shelf: no."})
    assert [v["origin"] for v in c.get(f"/incidents/{iid}/summary/versions").json()["items"]] == ["ai", "person"]
    dash = c.get("/incidents/actions/open").json()["items"]
    assert contain["id"] in [a["id"] for a in dash]

    # 5. Close-out rules.
    assert c.post(f"/incidents/{iid}/status", json={"status": "resolved"}).status_code == 422
    res = c.post(f"/incidents/{iid}/status", json={"status": "resolved", "fix_text": "Replaced the worn infeed cam"})
    assert res.json()["incident"]["status"] == "resolved" and res.json()["summary_status"] == "ok"
    assert "Replaced the worn infeed cam" in llm.prompts[-1]
    assert c.post(f"/incidents/{iid}/status", json={"status": "closed"}).status_code == 409
    c.patch(f"/incident-actions/{contain['id']}", json={"status": "done"})
    closed = c.post(f"/incidents/{iid}/status", json={"status": "closed"}).json()["incident"]
    assert closed["status"] == "closed" and closed["closed_at"]
    assert c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "late"}).status_code == 409

    # 6. Learning loop: the next breakdown on the twin machine sees it.
    nxt = c.post("/incidents", json={"title": "Filler 2 jam at infeed", "machine_id": str(twin.id),
                                     "fault_code": "f231"}).json()
    seen_before = c.get(f"/incidents/{nxt['id']}/similar").json()["items"]
    assert seen_before[0]["incident"]["id"] == iid
    assert seen_before[0]["incident"]["fix_text"] == "Replaced the worn infeed cam"
    assert any(r.startswith("Same model") for r in seen_before[0]["reasons"])
    assert any("F-231" in r for r in seen_before[0]["reasons"])
    found = c.get("/incidents/search", params={"q": "worn cam"}).json()["items"]
    assert iid in [x["incident"]["id"] for x in found]
