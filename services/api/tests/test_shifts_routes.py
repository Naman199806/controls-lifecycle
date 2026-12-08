"""Shift handover and meeting routes (brief 93) on a real Postgres (all migrations, RLS) with a scripted LLM.

Needs STORE_TEST_DATABASE_URL or a pgvector testcontainer; skips otherwise. No network. Synthetic data only.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO / "db" / "migrations"
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})
UTC = timezone.utc


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def migrated_engine(repo: Path):
    """Engine on STORE_TEST_DATABASE_URL (or a testcontainer), migrated through 0028. Yields (engine, container)."""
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
    migrations = repo / "db" / "migrations"
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.shift_report')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((repo / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(migrations.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0028 existed
                files = [f for f in sorted(migrations.glob("0*_*.sql")) if f.name[:4] >= "0028"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((repo / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    return eng, container


@pytest.fixture(scope="module")
def engine():
    eng, container = migrated_engine(REPO)
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def tenant(engine, name, members=1):
    users = [uuid.uuid4() for _ in range(members)]
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        for i, u in enumerate(users):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": u, "r": "owner" if i == 0 else "member"})
    return str(tid), [str(u) for u in users]


class ShiftLLM:
    """Scripted, no network: one line per fact kind it can find, cited by short id; one invents a number."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        p = messages[0].text
        self.prompts.append(p)
        facts = dict(re.findall(r"^\[(F\d+)\] \w+: (.*)$", p, re.M))
        out = next(k for k, v in facts.items() if v.startswith("Output"))
        loss = next(k for k, v in facts.items() if v.startswith("Top loss 1"))
        hand = next((k for k, v in facts.items() if v.startswith("Handover")), out)
        good = re.search(r"Output (\d+) good units of (\d+)", facts[out])
        lines = [{"text": f"Made {good.group(1)} of {good.group(2)} planned.", "cites": [out]},
                 {"text": "Output was 3999 units.", "cites": [out]},
                 {"text": "The filler jam was the biggest loss.", "cites": [loss]},
                 {"text": "Next shift: replace the worn infeed cam.", "cites": [hand]}]
        return LLMResponse(text=json.dumps({"lines": lines}), model="fake-shift-1", usage=Usage(500, 80))


def seed_shift(engine, tid, uid, now):
    """A line with a Day shift that ended 2 h ago (8 h long) and a Swing shift running now. Counts, stops,
    an incident with a backdated handover and part, an SPC out-of-spec flag."""
    from store import incidents as inc
    from store import lines, machines, plants, tenant_session

    day_start = now - timedelta(hours=10)
    with tenant_session(engine, tid, uid) as s:
        ln = lines.create(s, plants.create(s, f"Shift plant {uuid.uuid4().hex[:4]}").id, "Filler line 1")
        filler = machines.create(s, ln.id, "Filler 1", oem="Krones", model="Modulfill")
        labeller = machines.create(s, ln.id, "Labeller 1", oem="Krones", model="Contiroll")
        s.conn.execute(text(
            "insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, "
            "scrap_count, ideal_cycle_seconds, source_row) values (:t, :l, :k, 'Day', :a, :b, 3600, 40, 6, 2)"),
            {"t": tid, "l": ln.id, "k": uuid.uuid4().hex, "a": day_start, "b": day_start + timedelta(hours=8)})
        for m, off, mins, code, txt, planned in ((filler, 60, 30, "JAM", "Bottle jam", False),
                                                 (filler, 180, 10, "JAM", "Bottle jam", False),
                                                 (labeller, 240, 20, "LBL", "Label web break", False),
                                                 (None, 360, 30, "BRK", "Break", True)):
            a = day_start + timedelta(minutes=off)
            s.conn.execute(text(
                "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                "reason_code, reason_text, planned, source_row) values (:t, :l, :m, :k, :a, :b, :c, :x, :p, 3)"),
                {"t": tid, "l": ln.id, "m": m.id if m else None, "k": uuid.uuid4().hex, "a": a,
                 "b": a + timedelta(minutes=mins), "c": code, "x": txt, "p": planned})
        i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=filler.id, fault_code="F-231",
                                         started_at=day_start + timedelta(hours=1)))
        inc.add_event(s, i.id, inc.EventIn(kind="handover", text="Cam looks worn, replace next shift",
                                           data={"from": "Ana", "to": "Raj"}, ts=day_start + timedelta(hours=7),
                                           backdate_reason="Logged after the meeting"))
        inc.add_event(s, i.id, inc.EventIn(kind="part_used", data={"catalog": "1756-if16", "qty": 1},
                                           ts=day_start + timedelta(hours=2), backdate_reason="Logged late"))
        ia = inc.add_action(s, i.id, inc.ActionIn(kind="corrective", title="Replace infeed cam"))
        p = s.conn.execute(text("insert into process_parameter (id, tenant_id, machine_id, name, unit) values "
                                "(gen_random_uuid(), :t, :m, 'Fill temp', 'C') returning id"),
                           {"t": tid, "m": filler.id}).scalar_one()
        s.conn.execute(text(
            "insert into process_event (id, tenant_id, machine_id, parameter_id, kind, rule_id, title, start_ts, "
            "end_ts, sample_count, citation) values (gen_random_uuid(), :t, :m, :p, 'out_of_spec', 'above_usl', "
            "'Fill temp above USL', :a, :a, 3, 'AIAG SPC manual')"),
            {"t": tid, "m": filler.id, "p": p, "a": day_start + timedelta(hours=5)})
    calendar = {"tz": "UTC", "planned_output": 4000,
                "shifts": [{"name": "Day", "start": day_start.strftime("%H:%M"),
                            "end": (day_start + timedelta(hours=8)).strftime("%H:%M")},
                           {"name": "Swing", "start": (day_start + timedelta(hours=8)).strftime("%H:%M"),
                            "end": (day_start + timedelta(hours=16)).strftime("%H:%M")}],
                "thresholds": {"max_safety_events": 0, "max_scrap_rate": 0.02, "max_spec_flags": 0,
                               "min_attainment": 0.95, "max_unplanned_minutes": 45}}
    return type("Seed", (), {"line": ln, "filler": filler, "incident": i, "incident_action": ia,
                             "day_start": day_start, "calendar": calendar})


@pytest.fixture
def env(engine, monkeypatch):
    from api.routes import shifts
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(shifts.router)            # until main.py registers it (see PR notes)
    tid, (ana, raj) = tenant(engine, "Shift routes A", members=2)
    llm = ShiftLLM()
    c.app.dependency_overrides[shifts.get_shift_llm] = lambda: llm
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    seed = seed_shift(engine, tid, ana, now)
    who.current = principal(tenant=tid, user=ana, scopes=SCOPES)
    yield type("Env", (), {"c": c, "who": who, "llm": llm, "tid": tid, "ana": ana, "raj": raj, "seed": seed,
                           "now": now, "principal": principal, "engine": engine})


def test_calendar_default_validation_and_save(env):
    c, ln = env.c, env.seed.line
    d = c.get(f"/lines/{ln.id}/shift-calendar").json()
    assert d["is_default"] and [s["name"] for s in d["shifts"]] == ["Early", "Late", "Night"]
    bad = dict(env.seed.calendar, shifts=[{"name": "A", "start": "06:00", "end": "15:00"},
                                          {"name": "B", "start": "14:00", "end": "22:00"}])
    r = c.put(f"/lines/{ln.id}/shift-calendar", json=bad)
    assert r.status_code == 422 and "overlap" in r.text
    assert c.put(f"/lines/{ln.id}/shift-calendar", json=dict(env.seed.calendar, tz="Mars/Base")).status_code == 422
    saved = c.put(f"/lines/{ln.id}/shift-calendar", json=env.seed.calendar).json()
    assert not saved["is_default"] and saved["planned_output"] == 4000
    assert saved["thresholds"]["max_unplanned_minutes"] == 45


def test_report_build_edit_sign_acknowledge(env):
    c, ln, now = env.c, env.seed.line, env.now.isoformat()
    c.put(f"/lines/{ln.id}/shift-calendar", json=env.seed.calendar)
    ov = c.get(f"/lines/{ln.id}/shift", params={"now": now}).json()
    assert ov["needs_build"] and ov["last_ended"]["name"] == "Day" and ov["current"]["name"] == "Swing"

    r = c.post(f"/lines/{ln.id}/shift-reports", json={}, params={"now": now})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "draft" and rep["shift_name"] == "Day"
    tiles = {t["key"]: t for t in rep["tiles"]}
    assert tiles["delivery"]["status"] == "red" and "90.0%" in tiles["delivery"]["display"]
    assert tiles["cost"]["status"] == "red" and tiles["cost"]["value"] == 60
    assert tiles["quality"]["status"] == "red"                      # out-of-spec flag; scrap 1.1% is fine
    assert tiles["safety"]["status"] == "no_data"
    secs = {s["key"]: s for s in rep["sections"]}
    assert [s["key"] for s in rep["sections"]][:3] == ["output", "oee", "stops"]
    assert secs["output"]["facts"][0]["text"] == "Output 3600 good units of 4000 planned (90.0%)"
    assert any("Filler 1, Bottle jam, 40 min in 2 stops" in f["text"] for f in secs["oee"]["facts"])
    assert len(secs["stops"]["facts"]) == 3
    assert any(f["text"].startswith("Incident open: Infeed jam") for f in secs["incidents"]["facts"])
    assert any("Cam looks worn" in f["text"] for f in secs["incidents"]["facts"])
    assert secs["parts"]["facts"][0]["text"].startswith("Part used: 1756-IF16 x1")
    assert "Fill temp" in secs["process"]["facts"][0]["text"]
    assert any("Replace infeed cam" in f["text"] for f in secs["actions"]["facts"])
    nar = rep["narrative"]
    assert nar["origin"] == "ai" and nar["label"].startswith("AI suggestion")
    assert [ln_["text"] for ln_ in nar["lines"]] == ["Made 3600 of 4000 planned.", "The filler jam was the biggest loss.",
                                                     "Next shift: replace the worn infeed cam."]
    assert all(ln_["cite_labels"] for ln_ in nar["lines"]) and any("3999" in d for d in nar["dropped"])
    assert rep["summary_text"].startswith("Shift report: Filler line 1, Day") and "[F1]" in rep["summary_text"]
    assert rep["can_edit"] and not rep["can_sign"]
    rid = rep["id"]

    again = c.post(f"/shift-reports/{rid}/rebuild").json()
    assert again["id"] == rid and len(env.llm.prompts) == 2

    e = c.patch(f"/shift-reports/{rid}", json={"safety_events": 0, "lead_notes": "Cam on order", "by_name": "Ana"})
    assert e.status_code == 200, e.text
    e = e.json()
    assert {t["key"]: t["status"] for t in e["tiles"]}["safety"] == "green" and e["can_sign"]
    assert [x["field"] for x in e["edits"]] == ["lead_notes", "safety"] and e["edits"][0]["by_name"] == "Ana"
    n = c.patch(f"/shift-reports/{rid}", json={"narrative_text": "Ran 3600 of 4000.\nCam to replace."}).json()
    assert n["narrative"]["origin"] == "person" and n["narrative"]["label"] == "Edited by a person"
    s = c.post(f"/shift-reports/{rid}/sign", json={"name": "Ana"}).json()
    assert s["status"] == "signed" and s["signed_name"] == "Ana" and not s["can_acknowledge"]
    assert "Signed by Ana" in s["summary_text"] and "Safety events reported by the lead: 0" in s["summary_text"]
    assert c.patch(f"/shift-reports/{rid}", json={"lead_notes": "late"}).status_code == 409
    assert c.post(f"/shift-reports/{rid}/rebuild").status_code == 409
    assert c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "Ana"}).status_code == 409

    env.who.current = env.principal(tenant=env.tid, user=env.raj, scopes=SCOPES)
    got = c.get(f"/shift-reports/{rid}").json()
    assert got["can_acknowledge"]
    ack = c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "Raj"}).json()
    assert ack["status"] == "acknowledged" and ack["acknowledged_name"] == "Raj"
    lst = c.get(f"/lines/{ln.id}/shift-reports").json()["items"]
    assert lst[0]["id"] == rid and set(lst[0]["red_tiles"]) == {"quality", "delivery", "cost"}
    assert not c.get(f"/lines/{ln.id}/shift", params={"now": now}).json()["needs_build"]


def test_build_without_ai_scope_or_provider_keeps_the_facts(env):
    c, ln = env.c, env.seed.line
    c.put(f"/lines/{ln.id}/shift-calendar", json=env.seed.calendar)
    env.who.current = env.principal(tenant=env.tid, user=env.ana, scopes=frozenset({"plant:read", "plant:write"}))
    rep = c.post(f"/lines/{ln.id}/shift-reports", json={"shift": "current"}).json()
    assert rep["shift_name"] == "Swing" and rep["narrative"]["origin"] == "none"
    assert rep["narrative"]["status"] == "skipped" and env.llm.prompts == []
    assert rep["sections"][0]["facts"]
    from api.routes import shifts

    env.c.app.dependency_overrides[shifts.get_shift_llm] = lambda: None
    env.who.current = env.principal(tenant=env.tid, user=env.ana, scopes=SCOPES)
    rep = c.post(f"/lines/{ln.id}/shift-reports", json={"start": env.seed.day_start.isoformat()}).json()
    assert rep["shift_name"] == "Day" and rep["narrative"]["status"] == "not_configured"
    assert c.post(f"/lines/{ln.id}/shift-reports",
                  json={"start": (env.seed.day_start + timedelta(minutes=7)).isoformat()}).status_code == 422


def test_meeting_board_actions_problems_and_overdue(env):
    c, ln, now = env.c, env.seed.line, env.now
    c.put(f"/lines/{ln.id}/shift-calendar", json=env.seed.calendar)
    b = c.get(f"/lines/{ln.id}/meeting", params={"now": now.isoformat()}).json()
    assert [t["key"] for t in b["tiles"]] == ["safety", "quality", "delivery", "cost"]
    assert len(b["trend"]) == 7 and all(set(d["statuses"]) == {"safety", "quality", "delivery", "cost"}
                                        for d in b["trend"])
    assert [p["machine_name"] for p in b["problems"]] == ["Filler 1", "Labeller 1"]
    top = b["problems"][0]
    assert top["minutes"] == 40 and top["action"] is None and top["machine_href"].startswith("/machines/")
    assert [a["incident_title"] for a in b["incident_actions"]] == ["Infeed jam"]

    today = datetime.fromisoformat(b["today"]).date()
    late = c.post(f"/lines/{ln.id}/meeting-actions", json={
        "title": "Clean the infeed photo eye every shift", "category": "delivery", "owner_name": "Raj",
        "due_on": (today - timedelta(days=1)).isoformat(), "problem_key": top["key"]})
    assert late.status_code == 201, late.text
    assert late.json()["state"] == "overdue"
    linked = c.post(f"/lines/{ln.id}/meeting-actions", json={
        "incident_action_id": b["incident_actions"][0]["id"], "owner_name": "Ana",
        "due_on": (today + timedelta(days=2)).isoformat()}).json()
    assert linked["title"] == "Replace infeed cam" and linked["incident_href"].startswith("/incidents/")
    assert c.post(f"/lines/{ln.id}/meeting-actions", json={"title": " "}).status_code == 422

    b = c.get(f"/lines/{ln.id}/meeting", params={"now": now.isoformat()}).json()
    assert b["problems"][0]["action"]["owner_name"] == "Raj" and b["overdue"] == 1
    assert b["incident_actions"] == [] and len(b["actions"]) == 2
    assert {a["state"] for a in b["actions"]} == {"overdue", "open"}

    done = c.patch(f"/meeting-actions/{linked['id']}", json={"status": "done"}).json()
    assert done["status"] == "done"
    from store import incidents as inc
    from store import tenant_session

    with tenant_session(env.engine, env.tid, env.ana) as s:
        assert inc.get_action(s, env.seed.incident_action.id).status == "done"     # the same action
    moved = c.patch(f"/meeting-actions/{late.json()['id']}", json={"due_on": (today + timedelta(days=1)).isoformat()})
    assert moved.json()["state"] == "open"
    items = c.get(f"/lines/{ln.id}/meeting-actions").json()["items"]
    assert [a["title"] for a in items] == ["Clean the infeed photo eye every shift"]
    assert len(c.get(f"/lines/{ln.id}/meeting-actions", params={"include_closed_days": 1}).json()["items"]) == 2


def test_other_tenant_sees_nothing(env):
    c, ln = env.c, env.seed.line
    c.put(f"/lines/{ln.id}/shift-calendar", json=env.seed.calendar)
    rid = c.post(f"/lines/{ln.id}/shift-reports", json={}, params={"now": env.now.isoformat()}).json()["id"]
    tid_b, (ub,) = tenant(env.engine, "Shift routes B")
    env.who.current = env.principal(tenant=tid_b, user=ub, scopes=SCOPES)
    for path in (f"/lines/{ln.id}/shift-calendar", f"/lines/{ln.id}/shift", f"/lines/{ln.id}/meeting",
                 f"/shift-reports/{rid}", f"/lines/{ln.id}/meeting-actions"):
        assert c.get(path).status_code == 404, path
    assert c.post(f"/lines/{ln.id}/shift-reports", json={}).status_code == 404
    assert c.post(f"/shift-reports/{rid}/sign", json={"name": "B"}).status_code == 404
