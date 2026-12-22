"""Coverage for api.routes.fault_history (brief 267): last-time panel, explain (FakeLLM), fix capture, stats, repeats."""
from __future__ import annotations

import pytest
import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import store
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage

from api.core.auth import Principal
from api.routes import fault_history as fh
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal, repo
from v3_harness import TENANT_B, USER_B


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


MID, TID, FID, LID, PID = (uuid.uuid4() for _ in range(5))


def _cand(**kw):
    d = dict(id=FID, ticket_id=TID, machine_id=MID, model="PF755", fault_code="F004", alarm_text=None, cause="Fan seized",
             fix_text="Replaced fan", parts=["22-FAN1"], minutes=45, fixed_by_name="Ana", fixed_at=NOW - timedelta(days=3),
             number=12, title="Drive faulted")
    d.update(kw)
    return d


def _client(monkeypatch, scopes=WRITE | {"ai:use"}, llm=None):
    install_session(monkeypatch)
    c, who = client_for(fh.router, scopes=scopes)
    c.app.dependency_overrides[fh.get_fault_history_llm] = lambda: llm
    return c, who


def _reply(lines):
    return LLMResponse(text=json.dumps({"lines": lines}), model="fake-1", usage=Usage(300, 60))


def test_last_time_by_code_machine_and_ticket(monkeypatch):
    c, _ = _client(monkeypatch)
    r = repo(monkeypatch, "fault_history", candidates=[_cand()],
             subject_for_machine={"machine_id": MID, "model": "PF755", "fault_code": None, "alarm_text": None, "ticket_id": None},
             subject_for_ticket={"machine_id": MID, "model": "PF755", "fault_code": "F004", "alarm_text": None, "ticket_id": uuid.uuid4()})
    by_machine_and_code = c.get("/fault-history/last-time", params={"machine_id": str(MID), "fault_code": "F004"}).json()
    assert by_machine_and_code["items"][0]["rule"] == "machine_code" and by_machine_and_code["items"][0]["ticket_number"] == 12
    assert by_machine_and_code["items"][0]["href"] == f"/tickets/{TID}"
    only_machine = c.get("/fault-history/last-time", params={"machine_id": str(MID)}).json()
    assert only_machine["items"] == [] and only_machine["fault_code"] is None
    by_ticket = c.get("/fault-history/last-time", params={"ticket_id": str(uuid.uuid4())}).json()
    assert by_ticket["fault_code"] == "F004" and len(by_ticket["items"]) == 1
    free_text = c.get("/fault-history/last-time", params={"alarm_text": "overtemp"}).json()
    assert free_text["alarm_text"] == "overtemp"
    assert r.candidates.call_args.kwargs == {"fault_code": None, "alarm_text": "overtemp"}


def test_last_time_scope_user_and_validation(monkeypatch):
    c, who = _client(monkeypatch)
    repo(monkeypatch, "fault_history", candidates=[])
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get("/fault-history/last-time").status_code in (401, 403)
    who.current = Principal("service", None, who.current.tenant_id, READ)
    assert c.get("/fault-history/last-time").status_code == 403          # signed-in people only
    who.current = principal(scopes=READ)
    assert c.get("/fault-history/last-time", params={"fault_code": "x" * 81}).status_code == 422
    assert c.get("/fault-history/last-time", params={"ticket_id": "nope"}).status_code == 422
    repo(monkeypatch, "fault_history", subject_for_ticket=store.StoreNotFound("ticket"))
    assert c.get("/fault-history/last-time", params={"ticket_id": str(TID)}).status_code == 404


def test_explain_ok_logs_usage_and_cites_fix(monkeypatch):
    llm = FakeLLM([_reply([{"text": "Ana replaced the fan, 45 minutes.", "cites": ["F1"]}])])
    c, _ = _client(monkeypatch, llm=llm)
    repo(monkeypatch, "fault_history", candidates=[_cand()],
         subject_for_machine={"machine_id": MID, "model": "PF755", "fault_code": None, "alarm_text": None, "ticket_id": None})
    recorded = []

    @contextmanager
    def svc(engine):
        yield "svc"

    monkeypatch.setattr(store, "service_session", svc)
    monkeypatch.setattr(store, "llm_call_log", N(record=lambda s, **kw: recorded.append(kw)), raising=False)
    body = c.post("/fault-history/explain", json={"machine_id": str(MID), "fault_code": "F004"}).json()
    assert body["ai_status"] == "ok" and body["lines"][0]["cites"] == [str(FID)]
    assert body["label"].startswith("AI summary")
    assert recorded and recorded[0]["input_tokens"] == 300 and recorded[0]["feature"] == "fault_history_summary"


def test_explain_degrades_without_provider_fixes_or_when_usage_log_fails(monkeypatch):
    c, _ = _client(monkeypatch, llm=None)
    repo(monkeypatch, "fault_history", candidates=[_cand()])
    body = c.post("/fault-history/explain", json={"fault_code": "F004", "machine_id": None}).json()
    assert body["ai_status"] == "no_fixes"                               # no machine in the subject: nothing matches
    repo(monkeypatch, "fault_history", candidates=[_cand()],
         subject_for_machine={"machine_id": MID, "model": "PF755", "fault_code": None, "alarm_text": None, "ticket_id": None})
    assert c.post("/fault-history/explain", json={"machine_id": str(MID), "fault_code": "F004"}).json()["ai_status"] == "not_configured"
    c2, _ = _client(monkeypatch, llm=FakeLLM([_reply([{"text": "Fan replaced.", "cites": ["F1"]}])]))

    @contextmanager
    def boom(engine):
        raise RuntimeError("db down")
        yield

    monkeypatch.setattr(store, "service_session", boom)
    ok = c2.post("/fault-history/explain", json={"machine_id": str(MID), "fault_code": "F004"})
    assert ok.status_code == 200 and ok.json()["ai_status"] == "ok"      # usage logging never fails the request
    assert c.post("/fault-history/explain", json={"fault_code": "y" * 81}).status_code == 422


def test_get_fault_history_llm_is_none_when_not_configured(monkeypatch):
    def nope():
        raise RuntimeError("no key")

    monkeypatch.setattr("ai.core.config.get_llm", nope)
    assert fh.get_fault_history_llm() is None
    monkeypatch.setattr("ai.core.config.get_llm", lambda: "llm")
    assert fh.get_fault_history_llm() == "llm"


def test_fault_fix_get_put_skip_and_errors(monkeypatch):
    c, who = _client(monkeypatch)
    prefill = {"ticket_id": TID, "answered": "fixed", "cause": "c", "fix_text": "f", "parts": [], "minutes": 5}
    r = repo(monkeypatch, "fault_history", prefill=prefill, record_fix=None, skip_fix=None)
    assert c.get(f"/tickets/{TID}/fault-fix").json()["answered"] == "fixed"
    body = {"your_name": " Ana ", "cause": "c", "fix_text": "f", "parts": ["x"], "minutes": 5}
    assert c.put(f"/tickets/{TID}/fault-fix", json=body).status_code == 200
    assert r.record_fix.call_args.args[2][1] == "Ana"
    assert c.post(f"/tickets/{TID}/fault-fix/skip", json={"your_name": "Ana"}).status_code == 200
    r.skip_fix.assert_called_once()
    assert c.put(f"/tickets/{TID}/fault-fix", json={**body, "your_name": ""}).status_code == 422
    assert c.put(f"/tickets/{TID}/fault-fix", json={**body, "minutes": -1}).status_code == 422
    assert c.put(f"/tickets/{TID}/fault-fix", json={**body, "parts": ["p"] * 13}).status_code == 422
    assert c.post(f"/tickets/{TID}/fault-fix/skip", json={}).status_code == 422
    r.prefill.side_effect = store.StoreNotFound("ticket")
    who.current = principal(tenant=TENANT_B, user=USER_B)                # another company's ticket
    assert c.get(f"/tickets/{TID}/fault-fix").status_code == 404
    r.record_fix.side_effect = store.StoreNotFound("ticket")
    assert c.put(f"/tickets/{TID}/fault-fix", json=body).status_code == 404
    who.current = principal(scopes=READ)
    assert c.put(f"/tickets/{TID}/fault-fix", json=body).status_code in (401, 403)


def test_stats_and_repeat_faults(monkeypatch):
    c, _ = _client(monkeypatch)
    r = repo(monkeypatch, "fault_history", stats={"days": 30, "closed": 10, "written": 6, "skipped": 2, "not_asked": 2})
    assert c.get(f"/plants/{PID}/fault-fix-stats").json()["written"] == 6
    assert c.get(f"/plants/{PID}/fault-fix-stats", params={"days": 0}).status_code == 422
    assert c.get(f"/plants/{PID}/fault-fix-stats", params={"days": 366}).status_code == 422
    r.stats.side_effect = store.StoreNotFound("plant")
    assert c.get(f"/plants/{PID}/fault-fix-stats").status_code == 404

    base = NOW - timedelta(days=20)

    def occ(n, at, fixed):
        return {"id": uuid.uuid4(), "machine_id": MID, "line_id": LID, "fault_code": "F004", "alarm_text": None, "number": n,
                "title": "Jam", "occurred_at": at, "fixed_at": fixed}

    rows = [occ(1, base, base + timedelta(hours=2)), occ(2, base + timedelta(days=5), base + timedelta(days=5, hours=1)),
            occ(3, base + timedelta(days=9), None), {**occ(4, base, None), "machine_id": None, "fault_code": None, "alarm_text": "x"}]
    r = repo(monkeypatch, "fault_history", occurrences=rows, machine_names={MID: "Filler 1"})
    body = c.get(f"/lines/{LID}/repeat-faults").json()
    assert body["repeat_faults"] == 1 and body["recurrences"] == 2
    assert body["items"][0]["machine"] == "Filler 1" and body["items"][0]["times"] == 3
    assert c.get(f"/lines/{LID}/repeat-faults", params={"lookback_days": 3}).status_code == 422
    r.occurrences.return_value = []
    r.machine_names.return_value = {}
    assert c.get(f"/lines/{LID}/repeat-faults", params={"lookback_days": 90}).json()["items"] == []
