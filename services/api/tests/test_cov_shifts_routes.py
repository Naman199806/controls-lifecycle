"""Coverage for api.routes.shifts (brief 267). No Postgres: store.shifts and the KPI readers are tenant-scoped fakes
returning real store dataclasses; the shift rules (rules.shift), narrative checker and report mapping are the real code.
The AI narrative is scripted (never the network)."""
from __future__ import annotations

import dataclasses
import typing
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
import store
from store import incidents as inc
from store import shifts as sh
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

from api.routes import shifts as routes
from v3_harness import TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

UTC = timezone.utc
NOW = "2026-12-15T10:00:00Z"
NOW_DT = datetime(2026, 12, 15, 10, tzinfo=UTC)
NIGHT_START = datetime(2026, 12, 14, 22, tzinfo=UTC)
NIGHT_END = datetime(2026, 12, 15, 6, tzinfo=UTC)
WRITE = frozenset({"plant:read", "plant:write"})
AI = frozenset({"plant:read", "plant:write", "ai:use"})


def mk(cls, **kw):
    hints = typing.get_type_hints(cls)
    out = dict(kw)
    for f in dataclasses.fields(cls):
        if f.name in out or f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING:
            continue
        t = hints[f.name]
        o = typing.get_origin(t)
        if o is typing.Union:
            out[f.name] = None
        elif o is dict or t is dict:
            out[f.name] = {}
        elif o is list:
            out[f.name] = []
        elif t is str:
            out[f.name] = f.name
        elif t is int:
            out[f.name] = 1
        elif t is bool:
            out[f.name] = False
        elif t is uuid.UUID:
            out[f.name] = uuid.uuid4()
        elif t is datetime:
            out[f.name] = NOW_DT
        elif t is date:
            out[f.name] = NOW_DT.date()
        else:
            out[f.name] = None
    return cls(**out)


class FakeShifts:
    MeetingActionIn = sh.MeetingActionIn

    def __init__(self):
        self.cals, self.reports, self.actions = {}, {}, {}
        self.incidents, self.handovers, self.parts, self.flags, self.open_ia = [], [], [], [], []
        self.safety = {}
        self.line_names = {}

    # tenants are tracked through the session handed in
    def _mine(self, s, table):
        return {k: v for k, (t, v) in table.items() if t == s.tenant_id}

    def get_calendar(self, s, line_id):
        store.lines.get(s, line_id)
        return self.cals.get((s.tenant_id, line_id))

    def set_calendar(self, s, line_id, *, tz, shifts, planned_output, thresholds):
        row = sh.CalendarRow(line_id=line_id, tz=tz, shifts=shifts, planned_output=planned_output,
                             thresholds=thresholds, updated_by=None, updated_at=NOW_DT)
        self.cals[(s.tenant_id, line_id)] = row
        return row

    def find_report(self, s, line_id, start):
        for r in self._mine(s, self.reports).values():
            if r.line_id == line_id and r.start_at == start:
                return r
        return None

    def get_report(self, s, rid):
        got = self._mine(s, self.reports).get(rid)
        if got is None:
            raise StoreNotFound(f"shift report {rid} not found")
        return got

    def list_reports(self, s, line_id, *, cursor=None, limit=20):
        store.lines.get(s, line_id)
        rows = [r for r in self._mine(s, self.reports).values() if r.line_id == line_id][:limit]
        return store.Page(items=rows, next_cursor=None)

    def save_draft(self, s, line_id, *, shift_name, shift_day, start_at, end_at, sections, narrative, narrative_status,
                   model):
        cur = self.find_report(s, line_id, start_at)
        r = mk(sh.Report, id=cur.id if cur else uuid.uuid4(), line_id=line_id, line_name=self.line_names.get(line_id, "Line 1"),
               shift_name=shift_name, shift_day=shift_day, start_at=start_at, end_at=end_at, status="draft",
               sections=sections, narrative=narrative, narrative_status=narrative_status, model=model,
               safety=dict(cur.safety) if cur else {}, edits=list(cur.edits) if cur else [],
               lead_notes=cur.lead_notes if cur else None)
        self.reports[r.id] = (s.tenant_id, r)
        return r

    def edit_report(self, s, rid, *, narrative_text=sh.UNSET, lead_notes=sh.UNSET, safety_events=sh.UNSET,
                    safety_notes=sh.UNSET, by_name=None):
        r = self.get_report(s, rid)
        if r.status != "draft":
            raise StoreInvalidTransition("a signed report is frozen")
        safety = dict(r.safety)
        if safety_events is not sh.UNSET:
            safety["events"] = safety_events
        if safety_notes is not sh.UNSET:
            safety["notes"] = safety_notes
        nar = r.narrative
        if narrative_text is not sh.UNSET:
            nar = {"origin": "person", "lines": [{"text": narrative_text, "cites": []}], "dropped": []}
        r = dataclasses.replace(r, safety=safety, narrative=nar,
                                lead_notes=r.lead_notes if lead_notes is sh.UNSET else lead_notes,
                                edits=r.edits + [{"at": "t", "by": USER_A, "by_name": by_name, "field": "x"}])
        self.reports[rid] = (s.tenant_id, r)
        return r

    def sign(self, s, rid, name):
        r = self.get_report(s, rid)
        if not isinstance(r.safety.get("events"), int):
            raise StoreInvalidInput("report the shift's safety events (0 if none) before signing")
        r = dataclasses.replace(r, status="signed", signed_name=name, signed_by=uuid.UUID(s.user_id), signed_at=NOW_DT)
        self.reports[rid] = (s.tenant_id, r)
        return r

    def acknowledge(self, s, rid, name):
        r = self.get_report(s, rid)
        if r.status != "signed":
            raise StoreInvalidTransition("only a signed report can be acknowledged")
        if r.signed_by == uuid.UUID(s.user_id):
            raise StoreInvalidTransition("the incoming lead acknowledges, not the person who signed")
        r = dataclasses.replace(r, status="acknowledged", acknowledged_name=name, acknowledged_at=NOW_DT)
        self.reports[rid] = (s.tenant_id, r)
        return r

    def safety_by_day(self, s, line_id, start, end):
        return dict(self.safety)

    def incidents_in_window(self, s, *a):
        return list(self.incidents)

    def handover_notes(self, s, *a):
        return list(self.handovers)

    def parts_used(self, s, *a):
        return list(self.parts)

    def process_flags(self, s, *a):
        return list(self.flags)

    def open_incident_actions(self, s, line_id):
        return list(self.open_ia)

    def add_action(self, s, line_id, a):
        if not a.title.strip():
            raise StoreInvalidInput("title is required")
        act = mk(sh.MeetingAction, line_id=line_id, title=a.title, category=a.category, owner_name=a.owner_name,
                 due_on=a.due_on, status="open", problem_key=a.problem_key, meeting_day=a.meeting_day,
                 incident_action_id=a.incident_action_id, shift_report_id=a.shift_report_id)
        self.actions[act.id] = (s.tenant_id, act)
        return act

    def update_action(self, s, aid, **kw):
        got = self._mine(s, self.actions).get(aid)
        if got is None:
            raise StoreNotFound("meeting action not found")
        got = dataclasses.replace(got, **kw)
        self.actions[aid] = (s.tenant_id, got)
        return got

    def list_actions(self, s, line_id, *, closed_since=None):
        return [a for a in self._mine(s, self.actions).values() if a.line_id == line_id
                and (a.status == "open" or (closed_since and a.meeting_day >= closed_since))]


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fake = FakeShifts()
    monkeypatch.setattr(routes, "_repo", lambda: fake)
    monkeypatch.setattr("api.routes.carry.on_signed", lambda s, kind, handover_id: None)    # tested in test_carry_routes
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_shift_llm] = lambda: None
    who.current = principal(scopes=WRITE)
    s = N(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    plant = store.plants.create(s, "P")
    line = store.lines.create(s, plant.id, "Line 1")
    fake.line_names[line.id] = "Line 1"
    runs, events = [], []
    monkeypatch.setattr(routes, "_kpi_inputs", lambda sess, lid, a, b: _kpi(runs, events, a, b))
    # brief 357: downtime is read through store.downtime, faked (conftest) from this stop log
    monkeypatch.setattr(store.kpis, "events_for_line", lambda sess, lid, a, b: _kpi(runs, events, a, b)[3],
                        raising=False)
    monkeypatch.setattr(store.kpis, "unread_rows", lambda *a: [], raising=False)    # brief 383: on real Postgres
    return c, who, fake, line, runs, events


def _kpi(runs, events, a, b):
    from api.routes.kpis import _periods, _stops
    r = [x for x in runs if x.ended_at > a and x.started_at < b]
    e = [x for x in events if x.ended_at > a and x.started_at < b]
    return _periods(r), _stops(e), {str(x.machine_id): x.machine_name for x in e if x.machine_id}, e


def _run(line, good=400, scrap=10, start=NIGHT_START, end=NIGHT_END):
    return mk(store_kpis().StoredRun, line_id=line.id, machine_id=None, started_at=start, ended_at=end, good=good,
              scrap=scrap, ideal_cycle_seconds=30.0, source_file="runs.csv", source_row=2, shift="Night")


def store_kpis():
    from store import kpis
    return kpis


def _stop(line, minutes, at, machine=None, name=None, code="E1", text="Jam", planned=False):
    return mk(store_kpis().StoredEvent, line_id=line.id, machine_id=machine, machine_name=name, started_at=at,
              ended_at=at + timedelta(minutes=minutes), reason_code=code, reason_text=text, planned=planned,
              source_file="stops.csv", source_row=3, oee_loss=None)


def _build(c, line, **body):
    return c.post(f"/lines/{line.id}/shift-reports", params={"now": NOW}, json=body)


# ---- calendar -------------------------------------------------------------------------------------------

def test_calendar_default_then_set_then_rejected(env):
    c, _, _, line, _, _ = env
    d = c.get(f"/lines/{line.id}/shift-calendar").json()
    assert d["is_default"] is True and [x["name"] for x in d["shifts"]] == ["Early", "Late", "Night"]
    body = {"tz": "Europe/Berlin", "shifts": [{"name": " Day ", "start": "06:00", "end": "18:00"},
                                              {"name": "Night", "start": "18:00", "end": "06:00"}],
            "planned_output": 500, "thresholds": {"max_scrap_rate": 0.05}}
    ok = c.put(f"/lines/{line.id}/shift-calendar", json=body)
    assert ok.status_code == 200 and ok.json()["is_default"] is False and ok.json()["thresholds"]["max_scrap_rate"] == 0.05
    assert c.get(f"/lines/{line.id}/shift-calendar").json()["planned_output"] == 500
    overlap = {"shifts": [{"name": "A", "start": "06:00", "end": "14:00"}, {"name": "B", "start": "13:00", "end": "20:00"}]}
    assert c.put(f"/lines/{line.id}/shift-calendar", json=overlap).status_code == 422
    assert c.put(f"/lines/{line.id}/shift-calendar", json={"tz": "Mars/Base", "shifts": body["shifts"]}).status_code == 422
    bad_th = {"shifts": body["shifts"], "thresholds": {"max_scrap_rate": 2}}
    assert c.put(f"/lines/{line.id}/shift-calendar", json=bad_th).status_code == 422
    for bad in ({"shifts": []}, {"shifts": [{"name": "A", "start": "6:00", "end": "14:00"}]},
                {"shifts": [{"name": "A", "start": "06:00", "end": "25:00"}]}, {"shifts": [{"name": "", "start": "06:00", "end": "14:00"}] }):
        assert c.put(f"/lines/{line.id}/shift-calendar", json=bad).status_code == 422, bad


def test_calendar_row_with_a_broken_zone_falls_back_to_utc():
    cal = routes._calendar_in(None, uuid.uuid4())
    cal = cal.model_copy(update={"tz": "Not/AZone"})
    assert routes._today(cal, NOW_DT) == NOW_DT.date()


# ---- overview -------------------------------------------------------------------------------------------

def test_overview_says_what_runs_and_what_needs_building(env):
    c, _, _, line, _, _ = env
    o = c.get(f"/lines/{line.id}/shift", params={"now": NOW}).json()
    assert o["current"]["name"] == "Early" and o["last_ended"]["name"] == "Night" and o["needs_build"] is True
    assert o["last_report"] is None and o["reports"] == []
    assert _build(c, line).status_code == 201
    o = c.get(f"/lines/{line.id}/shift", params={"now": NOW}).json()
    assert o["needs_build"] is False and o["last_report"]["shift_name"] == "Night" and len(o["reports"]) == 1
    assert c.get(f"/lines/{line.id}/shift", params={"now": "yesterday"}).status_code == 422
    naive = c.get(f"/lines/{line.id}/shift", params={"now": "2026-12-15T10:00:00"}).json()
    assert naive["current"]["name"] == "Early"
    offset = c.get(f"/lines/{line.id}/shift", params={"now": "2026-12-15T11:00:00+01:00"}).json()
    assert offset["now"].startswith("2026-12-15T10:00:00")
    assert c.get(f"/lines/{uuid.uuid4()}/shift").status_code == 404


# ---- building a report ------------------------------------------------------------------------------------

def test_build_turns_data_into_cited_facts_and_tiles(env):
    c, _, fake, line, runs, events = env
    m = uuid.uuid4()
    runs.append(_run(line))
    events.append(_stop(line, 40, datetime(2026, 12, 15, 1, tzinfo=UTC), machine=m, name="Filler"))
    events.append(_stop(line, 20, datetime(2026, 12, 15, 3, tzinfo=UTC), code=None, text=None))
    events.append(_stop(line, 15, datetime(2026, 12, 15, 4, tzinfo=UTC), planned=True, code="PM", text="Cleaning"))
    for i in range(16):
        events.append(_stop(line, 1 + i * 0.01, datetime(2026, 12, 14, 22, 5 + i, tzinfo=UTC), machine=m, name="Filler"))
    fake.incidents = [mk(sh.IncidentFact, title="Jam", status="resolved", severity=2, fault_code="E1", machine_name="Filler",
                         resolved_at=datetime(2026, 12, 15, 2, tzinfo=UTC), fix_text="Cleared"),
                      mk(sh.IncidentFact, title="Leak", status="open", severity=3, fault_code=None, machine_name=None,
                         resolved_at=None, fix_text=None)]
    fake.handovers = [mk(sh.HandoverNote, incident_title="Jam", text="Watch it", from_name="Ana", to_name="Bo"),
                      mk(sh.HandoverNote, incident_title="Leak", text="Mop", from_name=None, to_name=None)]
    fake.parts = [mk(sh.PartUsed, incident_title="Jam", catalog="1756-L61", qty=2)]
    fake.flags = [mk(sh.ProcessFlag, kind="out_of_spec", machine_name="Filler", parameter_name="Temp", title="High",
                     start_ts=datetime(2026, 12, 15, 1, tzinfo=UTC)),
                  mk(sh.ProcessFlag, kind="spc_rule", machine_name="Filler", parameter_name="Fill", title="Run of 7",
                     start_ts=datetime(2026, 12, 15, 2, tzinfo=UTC))]
    ia = mk(inc.Action, title="Add guard", incident_title="Jam", due_on=date(2026, 12, 20))
    fake.open_ia = [ia, mk(inc.Action, title="No due", incident_title="Leak", due_on=None)]
    r = _build(c, line)
    assert r.status_code == 201, r.text
    b = r.json()
    facts = {f["id"]: f for sec in b["sections"] for f in sec["facts"]}
    assert "output" in facts and facts["output"]["text"].startswith("Output 400 good units (no plan set") and "oee" in facts
    assert "downtime" in facts and "loss-1" in facts and "stops-more" in facts and "scrap" in facts
    assert any(k.startswith("inc-") for k in facts) and any(k.startswith("hand-") for k in facts)
    assert any(k.startswith("flag-") for k in facts) and any(k.startswith("part-") for k in facts)
    assert any(k.startswith("iact-") for k in facts)
    assert [t["key"] for t in b["tiles"]] == ["safety", "quality", "delivery", "cost"]
    assert b["narrative"]["status"] == "not_configured" and b["narrative"]["origin"] == "none" and b["narrative"]["label"] == "No summary yet"
    assert b["can_edit"] is True and b["can_sign"] is False and "Shift report: Line 1" in b["summary_text"]
    assert [f["label"] for f in b["sections"][0]["facts"]][0] == "F1"
    fixed = [f for f in b["sections"][3]["facts"] if f["id"].startswith("inc-")]
    assert any("repair: Cleared" in f["text"] for f in fixed) and any("Incident open" in f["text"] for f in fixed)


def test_build_with_no_data_and_with_a_plan(env):
    c, _, fake, line, runs, _ = env
    b = _build(c, line, shift="last").json()
    facts = {f["id"]: f["text"] for sec in b["sections"] for f in sec["facts"]}
    assert facts["output"] == "No production counts imported for this shift"
    runs.append(_run(line, good=0, scrap=0))
    c.put(f"/lines/{line.id}/shift-calendar", json={"shifts": [{"name": "Night", "start": "22:00", "end": "06:00"}],
                                                    "planned_output": 800})
    with_plan = _build(c, line).json()                          # rebuild a draft is allowed
    assert any("planned" in f["text"] for sec in with_plan["sections"] for f in sec["facts"] if f["id"] == "output")


def test_build_picks_a_window_and_refuses_what_is_not_there(env):
    c, _, _, line, _, _ = env
    cur = _build(c, line, shift="current").json()
    assert cur["shift_name"] == "Early"
    specific = _build(c, line, start="2026-12-14T14:00:00Z")
    assert specific.json()["shift_name"] == "Late"
    naive = _build(c, line, start="2026-12-14T06:00:00")
    assert naive.json()["shift_name"] == "Early"
    nowhere = _build(c, line, start="2026-12-14T15:30:00Z")
    assert nowhere.status_code == 422 and "No shift" in nowhere.text
    future = _build(c, line, start="2026-12-15T14:00:00Z")
    assert future.status_code == 422 and "not started" in future.text
    assert _build(c, line, shift="next").status_code == 422
    assert c.post(f"/lines/{line.id}/shift-reports", params={"now": "garbage"}, json={}).status_code == 422
    assert c.post(f"/lines/{uuid.uuid4()}/shift-reports", params={"now": NOW}, json={}).status_code == 404
    c.put(f"/lines/{line.id}/shift-calendar", json={"shifts": [{"name": "Late", "start": "14:00", "end": "22:00"}]})
    gap = c.post(f"/lines/{line.id}/shift-reports", params={"now": "2026-12-15T16:00:00Z"}, json={"shift": "current"})
    assert gap.status_code == 201
    between = c.post(f"/lines/{line.id}/shift-reports", params={"now": "2026-12-15T23:00:00Z"}, json={"shift": "current"})
    assert between.status_code == 409 and "No shift is running" in between.text


def test_no_ended_shift_in_the_last_week_is_a_409(env, monkeypatch):
    c, _, _, line, _, _ = env
    import rules.shift as rs
    monkeypatch.setattr(rs, "last_ended", lambda cal, ts: None)
    r = _build(c, line)
    assert r.status_code == 409 and "ended in the last 7 days" in r.text


def test_a_signed_report_is_never_rebuilt(env):
    c, _, fake, line, _, _ = env
    rid = _build(c, line).json()["id"]
    c.patch(f"/shift-reports/{rid}", json={"safety_events": 0})
    assert c.post(f"/shift-reports/{rid}/sign", json={"name": "Ana"}).status_code == 200
    again = _build(c, line)
    assert again.status_code == 409
    assert c.post(f"/shift-reports/{rid}/rebuild").status_code == 409


# ---- the AI narrative ----------------------------------------------------------------------------------------

def _narrate(monkeypatch, status="ok", boom=False, usage=(10, 4)):
    import ai.features.shift_report as feat
    calls = []

    def fake(llm, ctx):
        calls.append((llm, ctx))
        return N(ai_status=status, message=None if status == "ok" else "ai down", model="m-1",
                 usage=N(input_tokens=usage[0], output_tokens=usage[1]),
                 body=lambda: {"origin": "ai", "lines": [{"text": "Good shift", "cites": ["output", "nope"]}],
                               "dropped": ["x"]})

    monkeypatch.setattr(feat, "narrate", fake)
    return calls


def test_ai_narrative_is_used_only_with_the_ai_scope_and_logs_usage(env, monkeypatch):
    c, who, fake, line, runs, _ = env
    runs.append(_run(line))
    c.app.dependency_overrides[routes.get_shift_llm] = lambda: object()
    calls = _narrate(monkeypatch)
    logged = []
    import contextlib
    monkeypatch.setattr(store, "service_session", lambda engine: contextlib.nullcontext(object()))
    monkeypatch.setattr(store, "llm_call_log", N(record=lambda svc, **kw: logged.append(kw)), raising=False)
    skipped = _build(c, line).json()
    assert skipped["narrative"]["status"] == "skipped" and calls[-1][0] is None
    who.current = principal(scopes=AI)
    ai = _build(c, line).json()
    assert calls[-1][0] is not None and ai["narrative"]["origin"] == "ai" and ai["narrative"]["status"] == "ok"
    assert ai["narrative"]["lines"][0]["cite_labels"] == ["F1"] and ai["narrative"]["dropped"] == ["x"]
    assert ai["narrative"]["label"].startswith("AI suggestion") and ai["narrative"]["model"] == "m-1"
    assert logged and logged[-1]["feature"] == "shift_report" and logged[-1]["input_tokens"] == 10
    _narrate(monkeypatch, status="failed")
    failed = _build(c, line).json()["narrative"]
    assert failed["status"] == "failed" and failed["message"] == "ai down" and failed["lines"] == []
    rebuilt = c.post(f"/shift-reports/{ai['id']}/rebuild")
    assert rebuilt.status_code == 200


def test_usage_logging_skips_empty_and_swallows_errors(monkeypatch):
    p = principal()
    routes._log_usage(p, None, N(input_tokens=5, output_tokens=5), 1)
    routes._log_usage(p, "m", N(input_tokens=0, output_tokens=0), 1)

    def boom(engine):
        raise RuntimeError("db down")

    monkeypatch.setattr(store, "service_session", boom)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    routes._log_usage(p, "m", N(input_tokens=5, output_tokens=5), 1)


def test_get_shift_llm_degrades_to_none(monkeypatch):
    import ai.core.config as cfg
    monkeypatch.setattr(cfg, "get_llm", lambda: (_ for _ in ()).throw(RuntimeError("no key")))
    assert routes.get_shift_llm() is None
    sentinel = object()
    monkeypatch.setattr(cfg, "get_llm", lambda: sentinel)
    assert routes.get_shift_llm() is sentinel


def test_build_due_report_is_idempotent(env):
    c, _, fake, line, _, _ = env
    p = principal(scopes=WRITE)
    first = routes.build_due_report(p, line.id, None, now=NOW_DT)
    assert first is not None and first.shift_name == "Night"
    assert routes.build_due_report(p, line.id, None, now=NOW_DT) is None


# ---- list, read, edit, sign, acknowledge -----------------------------------------------------------------------

def test_list_get_edit_sign_acknowledge_flow(env):
    c, who, fake, line, runs, _ = env
    runs.append(_run(line))
    rid = _build(c, line).json()["id"]
    assert [i["id"] for i in c.get(f"/lines/{line.id}/shift-reports").json()["items"]] == [rid]
    assert c.get(f"/lines/{line.id}/shift-reports", params={"limit": 101}).status_code == 422
    got = c.get(f"/shift-reports/{rid}").json()
    assert got["can_sign"] is False and got["safety"]["events"] is None
    assert c.post(f"/shift-reports/{rid}/sign", json={"name": "Ana"}).status_code == 422          # safety count missing
    edited = c.patch(f"/shift-reports/{rid}", json={"safety_events": 2, "safety_notes": "near miss", "lead_notes": "ok",
                                                    "narrative_text": "All fine", "by_name": "Ana"}).json()
    assert edited["safety"] == {"events": 2, "notes": "near miss"} and edited["lead_notes"] == "ok"
    assert edited["narrative"]["origin"] == "person" and edited["narrative"]["label"] == "Edited by a person"
    assert edited["can_sign"] is True and "Safety events reported by the lead: 2 (near miss)" in edited["summary_text"]
    safety_tile = next(t for t in edited["tiles"] if t["key"] == "safety")
    assert safety_tile["status"] == "red"                                                          # 2 > default max 0
    only_notes = c.patch(f"/shift-reports/{rid}", json={"lead_notes": "later"}).json()
    assert only_notes["lead_notes"] == "later"
    for bad in ({"safety_events": -1}, {"safety_events": 1000}, {"lead_notes": "x" * 4001}, {"narrative_text": "x" * 4001}):
        assert c.patch(f"/shift-reports/{rid}", json=bad).status_code == 422
    assert c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "Bo"}).status_code == 409    # not signed yet
    signed = c.post(f"/shift-reports/{rid}/sign", json={"name": "Ana"}).json()
    assert signed["status"] == "signed" and signed["can_edit"] is False and signed["can_acknowledge"] is False
    assert c.patch(f"/shift-reports/{rid}", json={"lead_notes": "late"}).status_code == 409
    assert c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "Ana"}).status_code == 409   # the signer may not
    who.current = principal(user=uuid_user(), scopes=WRITE)
    seen = c.get(f"/shift-reports/{rid}").json()
    assert seen["can_acknowledge"] is True
    ack = c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "Bo"}).json()
    assert ack["status"] == "acknowledged" and ack["acknowledged_name"] == "Bo"
    for url in ("sign", "acknowledge"):
        assert c.post(f"/shift-reports/{rid}/{url}", json={"name": ""}).status_code == 422


def uuid_user():
    return "00000000-0000-0000-0000-00000000cccc"


def test_edit_without_sections_or_numbers_skips_the_tile_refresh(env):
    c, _, fake, line, _, _ = env
    rid = _build(c, line).json()["id"]
    tenant, r = fake.reports[uuid.UUID(rid)]
    fake.reports[r.id] = (tenant, dataclasses.replace(r, sections={"sections": [], "tiles": []}))
    out = c.patch(f"/shift-reports/{r.id}", json={"safety_events": 1})
    assert out.status_code == 200 and out.json()["safety"]["events"] == 1
    fake.reports[r.id] = (tenant, dataclasses.replace(r, sections={}))
    assert c.patch(f"/shift-reports/{r.id}", json={"safety_events": 1}).status_code == 200


def test_tenant_b_cannot_see_or_change_tenant_a_reports(env):
    c, who, _, line, _, _ = env
    rid = _build(c, line).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get(f"/shift-reports/{rid}").status_code == 404
    assert c.patch(f"/shift-reports/{rid}", json={"lead_notes": "x"}).status_code == 404
    assert c.post(f"/shift-reports/{rid}/sign", json={"name": "x"}).status_code == 404
    assert c.post(f"/shift-reports/{rid}/acknowledge", json={"name": "x"}).status_code == 404
    assert c.post(f"/shift-reports/{rid}/rebuild").status_code == 404
    assert c.get(f"/lines/{line.id}/shift-reports").status_code == 404
    assert c.get(f"/lines/{line.id}/shift-calendar").status_code == 404


# ---- the daily meeting -----------------------------------------------------------------------------------------

def test_meeting_board_tiles_trend_problems_and_actions(env):
    c, _, fake, line, runs, events = env
    m = uuid.uuid4()
    runs.append(_run(line, start=NOW_DT - timedelta(hours=8), end=NOW_DT - timedelta(hours=1)))
    events += [_stop(line, 30, NOW_DT - timedelta(hours=5), machine=m, name="Filler"),
               _stop(line, 12, NOW_DT - timedelta(hours=3), code=None, text=None)]
    fake.flags = [mk(sh.ProcessFlag, kind="out_of_spec", start_ts=NOW_DT - timedelta(hours=2)),
                  mk(sh.ProcessFlag, kind="spc_rule", start_ts=NOW_DT - timedelta(hours=60)),
                  mk(sh.ProcessFlag, kind="out_of_spec", start_ts=NOW_DT - timedelta(days=3))]
    fake.safety = {date(2026, 12, 15): 1}
    ia = mk(inc.Action, title="Add guard", incident_title="Jam", incident_id=uuid.uuid4())
    linked = mk(inc.Action, title="Linked", incident_title="Jam", incident_id=uuid.uuid4())
    fake.open_ia = [ia, linked]
    board0 = c.get(f"/lines/{line.id}/meeting", params={"now": NOW}).json()
    key = board0["problems"][0]["key"]
    assert board0["calendar_is_default"] is True and board0["problems"][0]["machine_name"] in ("Filler", None)
    assert [p["label"].split(" · ")[1] for p in board0["problems"]][0] in ("Jam", "No reason given")
    made = c.post(f"/lines/{line.id}/meeting-actions", json={"title": "Fix filler", "category": "quality", "owner_name": "Ana",
                                                            "due_on": "2000-01-01", "problem_key": key})
    assert made.status_code == 201 and made.json()["state"] == "overdue"
    c.post(f"/lines/{line.id}/meeting-actions", json={"title": "From incident", "incident_action_id": str(linked.id)})
    board = c.get(f"/lines/{line.id}/meeting", params={"now": NOW}).json()
    assert [t["key"] for t in board["tiles"]] == ["safety", "quality", "delivery", "cost"]
    assert next(t for t in board["tiles"] if t["key"] == "safety")["status"] == "red"
    assert len(board["trend"]) == 7 and board["overdue"] >= 1 and len(board["actions"]) == 2
    assert any(p["action"] and p["action"]["title"] == "Fix filler" for p in board["problems"])
    assert [a["title"] for a in board["incident_actions"]] == ["Add guard"]
    assert all(i["incident_href"].startswith("/incidents/") for i in board["incident_actions"])
    assert board["last_report"] is None
    _build(c, line)
    assert c.get(f"/lines/{line.id}/meeting", params={"now": NOW}).json()["last_report"]["shift_name"] == "Night"
    assert c.get(f"/lines/{line.id}/meeting", params={"now": "x"}).status_code == 422
    assert c.get(f"/lines/{uuid.uuid4()}/meeting").status_code == 404


def test_meeting_board_with_machine_less_stops(env):
    c, _, fake, line, runs, events = env
    events.append(_stop(line, 25, NOW_DT - timedelta(hours=4)))
    fake.flags = [mk(sh.ProcessFlag, kind="out_of_spec", start_ts=NOW_DT - timedelta(hours=2))]
    c.put(f"/lines/{line.id}/shift-calendar", json={"shifts": [{"name": "Day", "start": "06:00", "end": "18:00"}]})
    b = c.get(f"/lines/{line.id}/meeting", params={"now": NOW}).json()
    assert b["problems"][0]["machine_id"] is None and b["problems"][0]["label"].startswith("Line · ")


def test_meeting_actions_crud_and_validation(env):
    c, who, fake, line, _, _ = env
    a = c.post(f"/lines/{line.id}/meeting-actions", json={"title": "Order spare", "category": "cost", "due_on": "2099-01-01"})
    assert a.status_code == 201 and a.json()["state"] == "open" and a.json()["carried"] is False
    aid = a.json()["id"]
    assert [x["id"] for x in c.get(f"/lines/{line.id}/meeting-actions").json()["items"]] == [aid]
    upd = c.patch(f"/meeting-actions/{aid}", json={"status": "done", "owner_name": "Bo", "title": "Order two"}).json()
    assert upd["status"] == "done" and upd["state"] == "done" and upd["owner_name"] == "Bo"
    assert c.get(f"/lines/{line.id}/meeting-actions").json()["items"] == []
    closed = c.get(f"/lines/{line.id}/meeting-actions", params={"include_closed_days": 31}).json()["items"]
    assert [x["id"] for x in closed] == [aid]
    assert c.get(f"/lines/{line.id}/meeting-actions", params={"include_closed_days": 32}).status_code == 422
    assert c.patch(f"/meeting-actions/{aid}", json={"status": "later"}).status_code == 422
    assert c.patch(f"/meeting-actions/{aid}", json={"title": ""}).status_code == 422
    assert c.patch(f"/meeting-actions/{aid}", json={"category": "fun"}).status_code == 422
    assert c.patch(f"/meeting-actions/{uuid.uuid4()}", json={"status": "done"}).status_code == 404
    assert c.post(f"/lines/{line.id}/meeting-actions", json={"title": "  "}).status_code == 422
    assert c.post(f"/lines/{line.id}/meeting-actions", json={"title": "t", "category": "x"}).status_code == 422
    assert c.post(f"/lines/{line.id}/meeting-actions", json={"title": "x" * 301}).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.patch(f"/meeting-actions/{aid}", json={"status": "done"}).status_code == 404
    assert c.get(f"/lines/{line.id}/meeting-actions").status_code == 404
    assert c.post(f"/lines/{line.id}/meeting-actions", json={"title": "t"}).status_code == 404


def test_carried_actions_are_flagged(env):
    c, _, fake, line, _, _ = env
    old = mk(sh.MeetingAction, line_id=line.id, title="Old", status="open", meeting_day=date(2020, 1, 1), due_on=None,
             category="other", problem_key=None, incident_action_id=None, incident_id=None, incident_title=None)
    tenant = principal().tenant_id
    fake.actions[old.id] = (tenant, old)
    items = c.get(f"/lines/{line.id}/meeting-actions").json()["items"]
    assert items[0]["carried"] is True


# ---- small helpers -----------------------------------------------------------------------------------------------

def test_formatting_helpers():
    assert routes._fmt_min(5) == "5 min" and routes._fmt_min(60) == "1 h" and routes._fmt_min(90) == "1 h 30 min"
    assert routes._pct(None) == "n/a" and routes._pct(0.5) == "50.0%"
    assert routes._hhmm(datetime(2026, 1, 1, 7, 5, tzinfo=UTC)) == "07:05"
    assert routes._window_out(None) is None


def test_the_real_kpi_reader_feeds_the_report(monkeypatch):
    """_kpi_inputs reads runs and events from store.kpis (patched) and names machines the events lack."""
    from store import kpis as kpi_store
    line, m = uuid.uuid4(), uuid.uuid4()
    run = _run(N(id=line))
    ev = _stop(N(id=line), 10, NIGHT_START, machine=m, name=None)
    monkeypatch.setattr(kpi_store, "runs_for_line", lambda s, l, a, b: [run])
    monkeypatch.setattr(kpi_store, "events_for_line", lambda s, l, a, b: [ev])
    monkeypatch.setattr(kpi_store, "machine_names", lambda s, ids: {i: "Capper" for i in ids})
    periods, stops, names, events = routes._kpi_inputs(object(), line, NIGHT_START, NIGHT_END)
    assert len(periods) == 1 and len(stops) == 1 and names == {str(m): "Capper"} and events == [ev]


def test_line_name_reads_the_visible_line(env):
    c, _, _, line, _, _ = env
    s = N(tenant_id=principal().tenant_id, user_id=USER_A)
    assert routes._line_name(s, line.id) == "Line 1"
    with pytest.raises(StoreNotFound):
        routes._line_name(N(tenant_id=TENANT_B, user_id=USER_B), line.id)


def test_a_report_with_unread_time_says_so_on_screen_and_in_its_text(env):
    c, _, fake, line, _, _ = env
    rid = _build(c, line).json()["id"]
    quiet = c.get(f"/shift-reports/{rid}").json()
    assert quiet["not_read"] is None and "not read" not in quiet["summary_text"]
    mine = next(k for k, (_t, v) in fake.reports.items() if str(v.id) == rid)
    tenant, report = fake.reports[mine]
    fake.reports[mine] = (tenant, dataclasses.replace(report, not_read={
        "gaps": [{"start": "2026-12-14T23:00:00+00:00", "end": "2026-12-15T00:00:00+00:00", "reason": "the link dropped"}],
        "machines": ["Filler"]}))
    got = c.get(f"/shift-reports/{rid}").json()
    assert got["not_read"]["machines"] == ["Filler"]
    assert "Part of this shift was not read: 1 h 0 min (Filler)." in got["summary_text"]
