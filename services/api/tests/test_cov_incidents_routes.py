"""Coverage for api.routes.incidents (brief 267). No Postgres: store.incidents' database functions are replaced by a
tenant-scoped in-memory fake; its dataclasses, severity labels and ``timeline_facts`` stay the real ones.
The AI summary uses a scripted ``summarize`` (no network)."""
from __future__ import annotations

import io
from PIL import Image
import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
from parser.core import clean_image
import store
import store.live  # noqa: F401
from store import incidents as inc
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

from api.routes import incidents as routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


WRITE = frozenset({"plant:read", "plant:write"})
AI = frozenset({"plant:read", "plant:write", "ai:use"})
READ = frozenset({"plant:read"})
def _picture(fmt: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (2, 2), (9, 9, 9)).save(out, fmt)
    return out.getvalue()


PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused


class FakeIncidents:
    def __init__(self, db):
        self.db = db
        self.items, self.events, self.actions, self.sums = {}, {}, {}, []
        self.seen_status = None

    def _own(self, s, table):
        return {k: v for k, (t, v) in table.items() if t == s.tenant_id}

    def create(self, s, p):
        m = self.db.get(s, "machine", p.machine_id) if p.machine_id else None
        i = inc.Incident(
            id=uuid.uuid4(), machine_id=p.machine_id, machine_name=m.name if m else None, machine_oem="ACME" if m else None,
            machine_model="P1" if m else None, line_id=m.line_id if m else None, line_name="Line 1" if m else None,
            title=p.title, status="open", severity=p.severity, fault_code=inc.normalize_fault_code(p.fault_code),
            started_at=p.started_at or NOW - timedelta(hours=1), resolved_at=None, closed_at=None,
            downtime_event_id=p.downtime_event_id, opened_by=uuid.UUID(s.user_id), owner_id=None, summary=None,
            fix_text=None, created_at=NOW, updated_at=NOW)
        self.items[i.id] = (s.tenant_id, i)
        return i

    def get(self, s, iid):
        got = self._own(s, self.items).get(iid)
        if got is None:
            raise StoreNotFound(f"incident {iid} not found")
        return got

    def list_incidents(self, s, *, status=None, machine_id=None, line_id=None, cursor=None, limit=None):
        out = [i for i in self._own(s, self.items).values() if (not status or i.status in status)
               and (machine_id is None or i.machine_id == machine_id)]
        from store.pagination import Page
        return Page(items=out, next_cursor=None)

    def add_event(self, s, iid, e):
        self.get(s, iid)
        if e.backdate_reason is None and e.ts and e.ts < NOW - timedelta(minutes=5):
            raise StoreInvalidInput("backdating needs a reason")
        ev = inc.Event(id=uuid.uuid4(), incident_id=iid, ts=e.ts or datetime.now(timezone.utc), author_id=uuid.UUID(s.user_id),
                       kind=e.kind, text=e.text, result=e.result, data=dict(e.data), corrects=e.corrects,
                       backdate_reason=e.backdate_reason, backdated=bool(e.ts), created_at=NOW)
        self.events[ev.id] = (s.tenant_id, ev)
        return ev

    def list_events(self, s, iid, *, kinds=None):
        self.get(s, iid)
        return sorted([e for e in self._own(s, self.events).values() if e.incident_id == iid], key=lambda e: e.ts)

    def get_event(self, s, eid):
        got = self._own(s, self.events).get(eid)
        if got is None:
            raise StoreNotFound("event not found")
        return got

    def set_status(self, s, iid, to, *, note=None, fix_text=None, defer=None):
        cur = self.get(s, iid)
        self.seen_status = (to, fix_text, defer)
        if to == "resolved" and not fix_text:
            raise StoreInvalidInput("say briefly what fixed it before resolving")
        if to == "closed" and any(a.kind == "containment" and a.status == "open" and not a.deferred_reason
                                  and a.id not in (defer or {}) for a in self.list_actions(s, iid)):
            raise StoreInvalidTransition("every containment item must be done or explicitly deferred before closing")
        new = replace(cur, status=to, fix_text=fix_text or cur.fix_text)
        self.items[iid] = (s.tenant_id, new)
        return new

    def save_summary(self, s, iid, *, text, body, origin, model=None):
        self.get(s, iid)
        v = inc.Summary(id=uuid.uuid4(), incident_id=iid, origin=origin, text=text, body=dict(body), model=model,
                        created_by=None, created_at=NOW)
        self.sums.append((s.tenant_id, v))
        return v

    def list_summaries(self, s, iid):
        self.get(s, iid)
        return [v for t, v in self.sums if t == s.tenant_id and v.incident_id == iid]

    def add_action(self, s, iid, a):
        i = self.get(s, iid)
        act = inc.Action(id=uuid.uuid4(), incident_id=iid, incident_title=i.title, machine_id=i.machine_id, kind=a.kind,
                         title=a.title, owner_id=a.owner_id, due_on=a.due_on, status="open",
                         source_event_id=a.source_event_id, deferred_reason=None, work_order_id=None,
                         work_order_external_id=None, created_by=None, created_at=NOW, done_at=None)
        self.actions[act.id] = (s.tenant_id, act)
        return act

    def _action(self, s, aid):
        got = self._own(s, self.actions).get(aid)
        if got is None:
            raise StoreNotFound("action not found")
        return got

    def update_action(self, s, aid, **f):
        act = replace(self._action(s, aid), **f)
        self.actions[aid] = (s.tenant_id, act)
        return act

    def get_action(self, s, aid):
        return self._action(s, aid)

    def list_actions(self, s, iid):
        return [a for a in self._own(s, self.actions).values() if a.incident_id == iid]

    def open_actions(self, s, *, machine_id=None, limit=50):
        return [a for a in self._own(s, self.actions).values() if a.status == "open"]

    def action_work_order(self, s, aid):
        act = replace(self._action(s, aid), work_order_id=uuid.uuid4(), work_order_external_id="INC-1")
        self.actions[aid] = (s.tenant_id, act)
        return act

    def list_similar(self, s, machine_id, code, text, limit, exclude_id=None):
        self.similar_args = (machine_id, code, text, limit, exclude_id)
        return [inc.Similar(incident=i, score=0.9, reasons=["same machine"]) for i in self._own(s, self.items).values()
                if i.id != exclude_id and i.status in ("resolved", "closed")][:limit]

    def search_resolved(self, s, q, limit=10):
        return self.list_similar(s, None, None, q, limit)

    def part_status(self, s, catalogs):
        return {c: inc.PartStatus(c, "active", "https://src.test", 3) for c in catalogs if c == "1756-L61"}

    def downtime_event(self, s, did):
        if str(did) != str(DT):
            raise StoreNotFound("downtime event not found")
        return inc.DowntimeRef(id=DT, machine_id=None, line_id=None, started_at=NOW - timedelta(hours=2), ended_at=NOW,
                               reason_code="e-101", reason_text="Jam at filler")


DT = uuid.uuid4()


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fake = FakeIncidents(db)
    for name in ("create", "get", "list_incidents", "add_event", "list_events", "get_event", "set_status", "save_summary",
                 "list_summaries", "add_action", "update_action", "list_actions", "open_actions", "action_work_order",
                 "list_similar", "search_resolved", "part_status", "downtime_event", "get_action"):
        monkeypatch.setattr(inc, name, getattr(fake, name))
    monkeypatch.setattr("api.core.people.members_among", lambda s, ids: set(ids))    # brief 371: all are members
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_incident_llm] = lambda: None
    who.current = principal(scopes=WRITE)
    s = N(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    line = store.lines.create(s, store.plants.create(s, "P").id, "L1")
    machine = store.machines.create(s, line.id, "Filler")
    monkeypatch.setattr(store.live, "machine_states", lambda s, ids: {})
    return c, who, fake, machine


def _open(c, **kw):
    r = c.post("/incidents", json={"title": "Filler stopped", **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ---- list, open, prefill, search ----------------------------------------------------------------------

def test_open_and_list_with_filters(env):
    c, _, _, m = env
    a = _open(c, machine_id=str(m.id), fault_code=" e-101 ", severity=1)
    assert a["severity_label"] == "Line down" and a["links"]["machine"] == f"/machines/{m.id}"
    assert a["links"]["fault_code"].endswith("?code=E-101") and a["href"] == f"/incidents/{a['id']}"
    _open(c)
    assert len(c.get("/incidents").json()["items"]) == 2
    assert len(c.get("/incidents", params={"status": "open, monitoring"}).json()["items"]) == 2
    assert c.get("/incidents", params={"status": "closed"}).json()["items"] == []
    assert len(c.get("/incidents", params={"machine_id": str(m.id)}).json()["items"]) == 1
    for bad in ({"title": ""}, {"severity": 0}, {"severity": 5}, {"fault_code": "x" * 41}, {"machine_id": "no"}):
        assert c.post("/incidents", json={"title": "T", **bad}).status_code == 422
    assert c.get("/incidents", params={"limit": 201}).status_code == 422


def test_prefill_variants(env, monkeypatch):
    c, _, fake, m = env
    blank = c.get("/incidents/prefill").json()
    assert blank["source"] == "blank" and blank["title"] == "" and blank["seen_before"] == []
    mach = c.get("/incidents/prefill", params={"machine_id": str(m.id)}).json()
    assert mach["source"] == "machine" and mach["title"] == "Filler breakdown" and mach["machine_name"] == "Filler"
    trouble = c.get("/incidents/prefill", params={"machine_id": str(m.id), "source": "troubleshoot",
                                                  "fault_code": "f 7"}).json()
    assert trouble["source"] == "troubleshoot" and trouble["fault_code"] and trouble["title"].endswith(f"({trouble['fault_code']})")
    monkeypatch.setattr(store.live, "machine_states", lambda s, ids: {m.id: N(
        state="faulted", since=NOW - timedelta(minutes=9), reason_code="E9", reason_text="Overload")})
    live = c.get("/incidents/prefill", params={"machine_id": str(m.id)}).json()
    assert live["source"] == "live" and live["live_state"] == "faulted" and live["title"] == "Filler faulted: Overload"
    monkeypatch.setattr(store.live, "machine_states", lambda s, ids: {m.id: N(
        state="stopped", since=None, reason_code=None, reason_text=None)})
    assert c.get("/incidents/prefill", params={"machine_id": str(m.id)}).json()["title"] == "Filler stopped: no reason"
    monkeypatch.setattr(store.live, "machine_states", lambda s, ids: {m.id: N(state="running", since=None,
                                                                              reason_code=None, reason_text=None)})
    assert c.get("/incidents/prefill", params={"machine_id": str(m.id)}).json()["live_state"] == "running"
    dt = c.get("/incidents/prefill", params={"downtime_event_id": str(DT), "machine_id": str(m.id)}).json()
    assert dt["source"] == "downtime" and dt["title"].startswith("Filler: Jam at filler") and dt["downtime_event_id"] == str(DT)
    only_dt = c.get("/incidents/prefill", params={"downtime_event_id": str(DT)}).json()
    assert only_dt["title"] == "Jam at filler" and only_dt["fault_code"] == "E-101"
    assert c.get("/incidents/prefill", params={"downtime_event_id": str(uuid.uuid4())}).status_code == 404
    assert c.get("/incidents/prefill", params={"machine_id": str(uuid.uuid4())}).status_code == 404
    assert c.get("/incidents/prefill", params={"source": "mars"}).status_code == 422
    assert c.get("/incidents/prefill", params={"fault_code": "x" * 41}).status_code == 422


def test_prefill_lists_seen_before(env):
    c, _, fake, m = env
    done = _open(c, machine_id=str(m.id))
    c.post(f"/incidents/{done['id']}/status", json={"status": "resolved", "fix_text": "Cleaned"})
    seen = c.get("/incidents/prefill", params={"machine_id": str(m.id)}).json()["seen_before"]
    assert seen[0]["incident"]["id"] == done["id"] and seen[0]["reasons"] == ["same machine"]


def test_search_and_open_actions(env):
    c, _, _, m = env
    i = _open(c)
    c.post(f"/incidents/{i['id']}/status", json={"status": "resolved", "fix_text": "Cleaned"})
    assert len(c.get("/incidents/search", params={"q": "filler"}).json()["items"]) == 1
    assert c.get("/incidents/search", params={"q": ""}).status_code == 422
    assert c.get("/incidents/search", params={"q": "x", "limit": 21}).status_code == 422
    c.post(f"/incidents/{i['id']}/actions", json={"kind": "corrective", "title": "Fix guard"})
    assert [a["title"] for a in c.get("/incidents/actions/open", params={"machine_id": str(m.id)}).json()["items"]] == ["Fix guard"]


# ---- one incident ---------------------------------------------------------------------------------------

def test_view_shows_timeline_parts_people_and_blockers(env):
    c, _, _, m = env
    iid = _open(c, machine_id=str(m.id))["id"]
    c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "Looked", "author_name": " Ana "})
    c.post(f"/incidents/{iid}/events", json={"kind": "part_used", "text": "fan", "result": "worked",
                                             "data": {"catalog": "1756-L61", "series": "B", "qty": 2}})
    c.post(f"/incidents/{iid}/events", json={"kind": "part_used", "data": {"catalog": "UNKNOWN"}})
    c.post(f"/incidents/{iid}/events", json={"kind": "handover", "text": "to nights", "data": {"from": "A", "to": "B"}})
    c.post(f"/incidents/{iid}/actions", json={"kind": "containment", "title": "Fence it"})
    v = c.get(f"/incidents/{iid}").json()
    assert [e["kind_label"] for e in v["events"]] == ["Note", "Part used", "Part used", "Handover"]
    assert v["events"][0]["author_name"] == "Ana" and v["events"][0]["mine"] is True
    assert v["parts"][0]["lifecycle_status"] == "active" and v["parts"][0]["on_shelf"] == 3 and v["parts"][0]["qty"] == 2
    assert v["parts"][1]["lifecycle_status"] is None and v["parts"][1]["on_shelf"] == 0
    assert v["handover"]["text"] == "to nights" and v["tries"]["worked"] == 1 and len(v["close_blockers"]) == 1
    assert v["people"][0]["is_you"] is True and v["people"][0]["name"] == "Ana" and v["refresh_seconds"] == 10
    only = c.get(f"/incidents/{iid}", params={"kinds": "note, handover"}).json()
    assert [e["kind"] for e in only["events"]] == ["note", "handover"]
    bad = c.get(f"/incidents/{iid}", params={"kinds": "note,magic"})
    assert bad.status_code == 422 and "magic" in bad.text
    assert c.get(f"/incidents/{uuid.uuid4()}").status_code == 404


def test_events_need_a_reason_to_backdate(env):
    c, _, _, _ = env
    iid = _open(c)["id"]
    old = (NOW - timedelta(hours=3)).isoformat()
    assert c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "x", "ts": old}).status_code == 422
    ok = c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "x", "ts": old, "backdate_reason": "forgot"})
    assert ok.status_code == 201 and ok.json()["backdated"] is True
    for bad in ({"kind": "status_change"}, {"kind": "note", "text": "x" * 4001}, {"kind": "note", "result": "maybe"},
                {"kind": "note", "author_name": "x" * 121}):
        assert c.post(f"/incidents/{iid}/events", json=bad).status_code == 422
    assert c.post(f"/incidents/{uuid.uuid4()}/events", json={"kind": "note"}).status_code == 404


def test_status_changes_and_their_rules(env):
    c, _, fake, _ = env
    iid = _open(c)["id"]
    assert c.post(f"/incidents/{iid}/status", json={"status": "monitoring", "note": "watching"}).json()["summary_status"] == "skipped"
    assert c.post(f"/incidents/{iid}/status", json={"status": "resolved"}).status_code == 422
    fixed = c.post(f"/incidents/{iid}/status", json={"status": "resolved", "fix_text": "Replaced fuse"}).json()
    assert fixed["incident"]["status"] == "resolved" and fixed["summary_status"] == "skipped"       # no ai:use scope
    c.post(f"/incidents/{iid}/actions", json={"kind": "containment", "title": "Fence it"})
    blocked = c.post(f"/incidents/{iid}/status", json={"status": "closed"})
    assert blocked.status_code == 409
    aid = c.get(f"/incidents/{iid}/actions").json()["items"][0]["id"]
    closed = c.post(f"/incidents/{iid}/status", json={"status": "closed", "defer": [{"action_id": aid, "reason": "next week"}]})
    assert closed.status_code == 200 and fake.seen_status[2] == {uuid.UUID(aid): "next week"}
    assert c.post(f"/incidents/{iid}/status", json={"status": "gone"}).status_code == 422
    assert c.post(f"/incidents/{iid}/status", json={"status": "closed", "defer": [{"action_id": aid, "reason": ""}]}).status_code == 422


# ---- AI summary -------------------------------------------------------------------------------------------

def _scripted(monkeypatch, status="ok", boom=False):
    import ai.features.incident_summary as feat
    calls = []

    def summarize(llm, ctx):
        calls.append(ctx)
        if boom:
            raise RuntimeError("provider down")
        return N(ai_status=status, message=None if status == "ok" else "no AI", model="m-1", usage=N(input_tokens=10, output_tokens=5),
                 text=lambda: "Summary text [e1]", body=lambda: {"lines": []})

    monkeypatch.setattr(feat, "summarize", summarize)
    return calls


def test_generate_summary_keeps_a_cited_ai_version(env, monkeypatch):
    c, who, fake, m = env
    who.current = principal(scopes=AI)
    iid = _open(c, machine_id=str(m.id), fault_code="E1")["id"]
    for kind, text, data in (("measurement", "", {"value": 4.5, "unit": "bar"}), ("part_used", "", {"catalog": "1756-L61", "series": "B", "qty": 2}),
                             ("handover", "", {"from": "A", "to": "B"}), ("photo", "", {}), ("note", "hi", {"author_name": "Ana"})):
        c.post(f"/incidents/{iid}/events", json={"kind": kind, "text": text, "data": data})
    calls = _scripted(monkeypatch)
    logged = []
    monkeypatch.setattr(store, "service_session", lambda engine: __import__("contextlib").nullcontext(object()))
    monkeypatch.setattr(store, "llm_call_log", N(record=lambda svc, **kw: logged.append(kw)), raising=False)
    r = c.post(f"/incidents/{iid}/summary/generate").json()
    assert r["ai_status"] == "ok" and r["summary"]["origin"] == "ai" and "cites" in r["summary"]["label"]
    details = [e.detail for e in calls[0].events]
    assert details == ["4.5 bar", "1756-L61/B x2", "from A to B", "photo attached", ""]
    assert calls[0].machine == "Filler ACME P1" and logged[0]["feature"] == "incident_summary" and logged[0]["input_tokens"] == 10
    versions = c.get(f"/incidents/{iid}/summary/versions").json()["items"]
    assert len(versions) == 1
    edit = c.put(f"/incidents/{iid}/summary", json={"text": "Operator wording"}).json()
    assert edit["origin"] == "person" and edit["label"] == "Edited by a person"
    assert c.get(f"/incidents/{iid}").json()["current_summary"]["text"] == "Operator wording"
    assert c.put(f"/incidents/{iid}/summary", json={"text": ""}).status_code == 422
    assert c.put(f"/incidents/{iid}/summary", json={"text": "x" * 8001}).status_code == 422


@pytest.mark.parametrize("status", ["not_configured", "failed", "no_events"])
def test_generate_summary_reports_why_there_is_none(env, monkeypatch, status):
    c, who, _, _ = env
    who.current = principal(scopes=AI)
    iid = _open(c)["id"]
    _scripted(monkeypatch, status=status)
    r = c.post(f"/incidents/{iid}/summary/generate").json()
    assert r["ai_status"] == status and r["summary"] is None and r["message"] == "no AI"


def test_generate_needs_every_scope(env, monkeypatch):
    c, who, _, _ = env
    iid = _open(c)["id"]
    _scripted(monkeypatch)
    who.current = principal(scopes=frozenset({"plant:read", "ai:use"}))
    assert c.post(f"/incidents/{iid}/summary/generate").status_code == 403
    who.current = principal(scopes=frozenset({"plant:write", "ai:use"}))
    assert c.post(f"/incidents/{iid}/summary/generate").status_code == 403
    who.current = principal(scopes=AI)
    assert c.post(f"/incidents/{uuid.uuid4()}/summary/generate").status_code == 404


def test_resolve_writes_a_summary_and_a_failure_never_undoes_the_resolve(env, monkeypatch):
    c, who, _, _ = env
    who.current = principal(scopes=AI)
    monkeypatch.setattr(store, "service_session", lambda engine: __import__("contextlib").nullcontext(object()))
    monkeypatch.setattr(store, "llm_call_log", N(record=lambda svc, **kw: None), raising=False)
    iid = _open(c)["id"]
    _scripted(monkeypatch)
    ok = c.post(f"/incidents/{iid}/status", json={"status": "resolved", "fix_text": "Fuse"}).json()
    assert ok["summary_status"] == "ok" and ok["incident"]["status"] == "resolved"
    jid = _open(c)["id"]
    _scripted(monkeypatch, boom=True)
    bad = c.post(f"/incidents/{jid}/status", json={"status": "resolved", "fix_text": "Fuse"}).json()
    assert bad["summary_status"] == "failed" and bad["incident"]["status"] == "resolved"


def test_usage_logging_never_fails_the_request(monkeypatch):
    import ai.features.incident_summary as feat
    p = principal()
    routes._log_usage(p, None, N(input_tokens=1, output_tokens=1), 5)           # no model: nothing to log
    routes._log_usage(p, "m", N(input_tokens=0, output_tokens=0), 5)            # no tokens: nothing to log

    def boom(engine):
        raise RuntimeError("db down")

    monkeypatch.setattr(store, "service_session", boom)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    routes._log_usage(p, "m", N(input_tokens=1, output_tokens=1), 5)            # swallowed
    assert feat.FEATURE == "incident_summary"


def test_get_incident_llm_degrades_to_none(monkeypatch):
    import ai.core.config as cfg
    monkeypatch.setattr(cfg, "get_llm", lambda: (_ for _ in ()).throw(RuntimeError("not configured")))
    assert routes.get_incident_llm() is None
    sentinel = object()
    monkeypatch.setattr(cfg, "get_llm", lambda: sentinel)
    assert routes.get_incident_llm() is sentinel


# ---- similar, actions, photos -----------------------------------------------------------------------------

def test_similar_excludes_itself(env):
    c, _, fake, m = env
    a, b = _open(c, machine_id=str(m.id)), _open(c, machine_id=str(m.id))
    c.post(f"/incidents/{b['id']}/status", json={"status": "resolved", "fix_text": "x"})
    got = c.get(f"/incidents/{a['id']}/similar").json()["items"]
    assert [x["incident"]["id"] for x in got] == [b["id"]] and fake.similar_args[4] == uuid.UUID(a["id"])
    assert c.get(f"/incidents/{a['id']}/similar", params={"limit": 21}).status_code == 422
    assert c.get(f"/incidents/{uuid.uuid4()}/similar").status_code == 404


def test_actions_lifecycle_and_work_order(env):
    c, _, _, _ = env
    iid = _open(c)["id"]
    ev = c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "x"}).json()["id"]
    act = c.post(f"/incidents/{iid}/actions", json={"kind": "preventive", "title": "Add guard", "due_on": "2027-01-10",
                                                    "source_event_id": ev, "owner_id": str(uuid.uuid4())})
    assert act.status_code == 201 and act.json()["incident_href"] == f"/incidents/{iid}"
    aid = act.json()["id"]
    done = c.patch(f"/incident-actions/{aid}", json={"status": "done", "title": "Add the guard"}).json()
    assert done["status"] == "done" and done["title"] == "Add the guard"
    assert c.patch(f"/incident-actions/{aid}", json={}).status_code == 200
    assert c.patch(f"/incident-actions/{aid}", json={"status": "later"}).status_code == 422
    assert c.patch(f"/incident-actions/{aid}", json={"title": ""}).status_code == 422
    wo = c.post(f"/incident-actions/{aid}/work-order").json()
    assert wo["work_order_external_id"] == "INC-1"
    assert c.post(f"/incident-actions/{uuid.uuid4()}/work-order").status_code == 404
    assert c.patch(f"/incident-actions/{uuid.uuid4()}", json={"status": "done"}).status_code == 404
    for bad in ({"kind": "x", "title": "t"}, {"kind": "containment", "title": ""}, {"kind": "containment", "title": "t" * 301}):
        assert c.post(f"/incidents/{iid}/actions", json=bad).status_code == 422


def test_photos_are_checked_stored_and_served_per_tenant(env, monkeypatch):
    c, who, _, _ = env
    iid = _open(c)["id"]
    blobs = {}

    class Docs:
        def put(self, ref, tenant, data):
            blobs[(tenant, ref)] = data

        def get(self, ref, tenant):
            return blobs[(tenant, ref)]

    import jobqueue
    monkeypatch.setattr(jobqueue, "get_documents", lambda: Docs())
    r = c.post(f"/incidents/{iid}/photos", files={"file": ("a.png", PNG, "image/png")},
               data={"caption": "Burnt contactor", "author_name": " Ana "})
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["kind"] == "photo" and ev["text"] == "Burnt contactor" and ev["data"]["media_type"] == "image/png"
    assert ev["author_name"] == "Ana"
    got = c.get(f"/incidents/{iid}/photos/{ev['id']}")
    assert got.content == clean_image(PNG) and got.headers["content-type"] == "image/png" and got.headers["x-content-type-options"] == "nosniff"
    jpeg = c.post(f"/incidents/{iid}/photos", files={"file": ("a.jpg", _picture("JPEG"), "image/jpeg")})
    webp = c.post(f"/incidents/{iid}/photos", files={"file": ("a.webp", _picture("WEBP"), "image/webp")})
    assert jpeg.json()["data"]["photo_ref"].endswith(".jpg") and webp.json()["data"]["photo_ref"].endswith(".webp")
    assert c.post(f"/incidents/{iid}/photos", files={"file": ("a.png", b"GIF89a....", "image/gif")}).status_code == 422
    assert c.post(f"/incidents/{iid}/photos", files={"file": ("a.png", PNG, "image/png")}).status_code == 201
    assert c.post(f"/incidents/{uuid.uuid4()}/photos", files={"file": ("a.png", PNG, "image/png")}).status_code == 404
    assert c.post(f"/incidents/{iid}/photos", json={}).status_code == 400
    other = _open(c)["id"]
    assert c.get(f"/incidents/{other}/photos/{ev['id']}").status_code == 404                 # event of another incident
    note = c.post(f"/incidents/{iid}/events", json={"kind": "note", "text": "n"}).json()["id"]
    assert c.get(f"/incidents/{iid}/photos/{note}").status_code == 404                       # not a photo
    blobs.clear()
    assert c.get(f"/incidents/{iid}/photos/{ev['id']}").status_code == 404                   # bytes gone
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get(f"/incidents/{iid}/photos/{ev['id']}").status_code == 404


def test_tenant_b_sees_no_incident_of_tenant_a(env):
    c, who, _, _ = env
    iid = _open(c)["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=AI)
    assert c.get("/incidents").json()["items"] == []
    assert c.get(f"/incidents/{iid}").status_code == 404
    assert c.post(f"/incidents/{iid}/events", json={"kind": "note"}).status_code == 404
    assert c.post(f"/incidents/{iid}/status", json={"status": "monitoring"}).status_code == 404
    assert c.post(f"/incidents/{iid}/summary/generate").status_code == 404
    assert c.get(f"/incidents/{iid}/similar").status_code == 404
    assert c.get(f"/incidents/{iid}/summary/versions").status_code == 404


def test_image_type_sniffing():
    assert routes._image_type(PNG) == "image/png" and routes._image_type(b"\xff\xd8\xffx") == "image/jpeg"
    assert routes._image_type(b"RIFF....WEBPx") == "image/webp" and routes._image_type(b"plain") is None
