"""PM audit routes (brief 156) on in-memory stores, FakeLLM only.

GET /lines/{id}/pm/audit runs rules.pm_audit on every machine; POST .../summary lets AI write two cited sentences.
The router is mounted on a local app with in-memory stores, like test_pm_routes.py.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional
from uuid import UUID, uuid4

import pytest
import store
from parser.documents import PdfPage
from pm_plans_fake import FakePmPlans

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import pm as routes

from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

END = datetime(2026, 12, 1, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})


@dataclass
class WO:
    id: UUID
    external_id: str
    opened_at: datetime
    closed_at: Optional[datetime]
    description: Optional[str]
    failure_code: Optional[str] = None
    part_ref: Optional[str] = None
    raw_part_ref: Optional[str] = None
    type: str = "preventive"


class FakeWorkOrders:
    """store.work_orders.list_by_machine stand-in: newest first, keyset-ish paging by index."""

    def __init__(self):
        self.rows: dict[str, list[WO]] = {}

    def add(self, machine_id, days_ago, description, **kw):
        at = END - timedelta(days=days_ago)
        w = WO(uuid4(), kw.pop("ext", f"WO-{days_ago}"), at - timedelta(hours=2), at, description, **kw)
        self.rows.setdefault(str(machine_id), []).append(w)

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        items = sorted(self.rows.get(str(machine_id), []), key=lambda w: w.opened_at, reverse=True)
        i = int(cursor or 0)
        n = limit or 50
        nxt = str(i + n) if i + n < len(items) else None
        return SimpleNamespace(items=items[i:i + n], next_cursor=nxt)


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakePmPlans(db)
    wos = FakeWorkOrders()
    monkeypatch.setattr(store, "pm_plans", repo, raising=False)
    monkeypatch.setattr(store, "work_orders", wos, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Pack line 4")
    pal = store.machines.create(s, line.id, "Palletizing robot")
    wrap = store.machines.create(s, line.id, "Stretch wrapper")
    state = {"llm": None, "pages": {}}
    client.app.dependency_overrides[routes.get_pm_llm] = lambda: state["llm"]
    monkeypatch.setattr(routes, "_audit_manual_pages",
                        lambda p, m: (state["pages"].get(str(m), []), []))
    return client, who, repo, wos, state, {"line": line.id, "pal": pal.id, "wrap": wrap.id, "s": s}


def add_task(client, ids, machine="wrap", **kw):
    body = {"machine_id": str(ids[machine]), "title": "Inspect film carriage", "kind": "inspection",
            "interval_days": 14, "fault_codes": ["E-101"], **kw}
    r = client.post(f"/lines/{ids['line']}/pm/tasks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def seed(client, repo, wos, state, ids):
    add_task(client, ids)                                                    # wrapper: 14-day PM, covers E-101
    for d in (2, 16, 30, 44, 58, 72, 86):
        wos.add(ids["wrap"], d, "Inspect film carriage")
    wos.add(ids["wrap"], 10, "Replace drive belt", type="corrective")       # not a PM
    repo.add_failure(ids["s"], ids["wrap"], END - timedelta(days=27), code="E-101", label="Film break")
    add_task(client, ids, machine="pal", title="Inspect belt tension", interval_days=180, fault_codes=[])
    state["pages"][str(ids["pal"])] = [routes.pm_audit.PmAuditManualPage(
        document_id="doc-1", page=7, text="Inspect toothed belt tension every 3 months")]


def test_line_audit_flags_each_machine_with_its_records(env):
    client, _, repo, wos, state, ids = env
    seed(client, repo, wos, state, ids)
    r = client.get(f"/lines/{ids['line']}/pm/audit", params={"until": END.isoformat()})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["line_name"] == "Pack line 4" and "Nothing is changed automatically" in out["note"]
    by = {m["machine_name"]: m for m in out["audit"]["machines"]}
    wrap = by["Stretch wrapper"]
    kinds = [f["kind"] for f in wrap["flags"]]
    assert kinds == ["failure_despite_pm", "never_finds"]
    f = wrap["flags"][0]
    assert f["id"] == "F1" and f["rule_id"] == "PMA-2"
    refs = {e["ref"] for e in f["evidence"]}
    assert "WO-30" in refs and any(e["kind"] == "stop" and e["source"] == "incident" for e in f["evidence"])
    assert wrap["completion_pct"] == 1.0 and wrap["suggested_change"] == f["suggested_change"]
    pal = by["Palletizing robot"]
    assert [x["kind"] for x in pal["flags"]] == ["longer_than_oem"]
    ev = [e for e in pal["flags"][0]["evidence"] if e["kind"] == "manual_page"][0]
    assert (ev["document_id"], ev["page"]) == ("doc-1", 7)
    assert out["audit"]["counts"]["machines_flagged"] == 2 and out["audit"]["policy_version"] == "pm-audit-1.0"


def test_no_manual_interval_says_not_found_and_work_order_details_count(env):
    client, _, repo, wos, state, ids = env
    add_task(client, ids, machine="pal", title="Inspect belt tension", interval_days=30, fault_codes=[])
    for d in (5, 35, 65, 95, 125):
        wos.add(ids["pal"], d, "Inspect belt tension")
    wos.add(ids["pal"], 155, "Inspect belt tension", raw_part_ref="BELT-9")           # older finding
    out = client.get(f"/lines/{ids['line']}/pm/audit", params={"until": END.isoformat()}).json()
    pal = next(m for m in out["audit"]["machines"] if m["machine_name"] == "Palletizing robot")
    assert pal["oem_checks"][0]["message"] == "OEM interval not found"
    assert pal["flags"] == []                                  # 5 in a row without a finding: below 6
    wos.add(ids["pal"], 1, "Inspect belt tension")
    out = client.get(f"/lines/{ids['line']}/pm/audit", params={"until": END.isoformat()}).json()
    pal = next(m for m in out["audit"]["machines"] if m["machine_name"] == "Palletizing robot")
    assert [f["kind"] for f in pal["flags"]] == ["never_finds"] and pal["flags"][0]["proposed_interval_days"] == 45


def test_open_work_orders_are_not_completions(env):
    client, _, repo, wos, state, ids = env
    add_task(client, ids, fault_codes=[])
    for d in (5, 19, 33):
        wos.add(ids["wrap"], d, "Inspect film carriage")
    for w in wos.rows[str(ids["wrap"])][:2]:
        w.closed_at = None
    out = client.get(f"/lines/{ids['line']}/pm/audit", params={"until": END.isoformat()}).json()
    wrap = next(m for m in out["audit"]["machines"] if m["machine_name"] == "Stretch wrapper")
    assert wrap["completion"][0]["done"] == 1 and wrap["flags"][0]["kind"] == "low_completion"


def test_audit_needs_a_known_line(env):
    client, *_ = env
    assert client.get(f"/lines/{uuid4()}/pm/audit").status_code == 404


def test_summary_cites_flags_and_is_dropped_when_it_does_not(env):
    client, who, repo, wos, state, ids = env
    seed(client, repo, wos, state, ids)
    url = f"/lines/{ids['line']}/pm/audit/summary"
    body = {"until": END.isoformat()}
    r = client.post(url, json=body)
    assert r.json()["ai_status"] == "not_configured"
    state["llm"] = FakeLLM([LLMResponse(text=json.dumps({
        "summary": "The stretch wrapper stopped for E-101 soon after its PM [F1]. "
                   "The palletizing robot's belt check runs longer than its manual says [F3].",
        "cites": ["F1", "F3"]}), model="fake-1", usage=Usage(300, 50))])
    out = client.post(url, json=body).json()
    assert out["ai_status"] == "ok" and [c["id"] for c in out["cites"]] == ["F1", "F3"]
    assert out["label"].startswith("AI suggestion")
    state["llm"] = FakeLLM([LLMResponse(text=json.dumps({"summary": "All PMs are fine.", "cites": []}))])
    out = client.post(url, json=body).json()
    assert out["ai_status"] == "failed" and out["text"] is None


def test_manual_pages_reader_skips_an_unreadable_manual(env, monkeypatch):
    client, who, *_ , ids = env
    monkeypatch.undo()   # use the real reader below with its own stand-ins
    import store.documents as documents
    import store.manual_parts as manual_parts

    good, bad = uuid4(), uuid4()
    monkeypatch.setattr(manual_parts, "list_manuals", lambda s, m: [
        SimpleNamespace(document_id=good, filename="wrapper.pdf"), SimpleNamespace(document_id=bad, filename="old.pdf")])
    monkeypatch.setattr(documents, "get", lambda s, d: SimpleNamespace(storage_ref=str(d)))

    class Docs:
        def get(self, ref, tenant):
            if ref == str(bad):
                raise OSError("gone")
            return b"%PDF"

    monkeypatch.setattr("jobqueue.get_documents", lambda: Docs())
    monkeypatch.setattr("parser.documents.read_pdf",
                        lambda data: SimpleNamespace(pages=(PdfPage(3, ("Clean rollers weekly",)),)))
    monkeypatch.setattr(store, "tenant_session", _fake_session, raising=False)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    pages, notes = routes._audit_manual_pages(principal(scopes=SCOPES), uuid4())
    assert [(p.document_id, p.page, p.text) for p in pages] == [(str(good), 3, "Clean rollers weekly")]
    assert notes == ["old.pdf: could not be read, so its intervals were not checked"]


from contextlib import contextmanager  # noqa: E402


@contextmanager
def _fake_session(engine, tenant_id, user_id):
    yield FakeSession(tenant_id=tenant_id, user_id=user_id)
