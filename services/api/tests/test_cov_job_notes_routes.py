"""Coverage for api.routes.job_notes (brief 267): brief by incident/work order, summary view/draft/confirm, errors."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import store
from ai.core.fake import FakeLLM

from api.routes import job_notes as jn
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal, repo
from test_job_notes_routes import _inputs
from v3_harness import TENANT_B, USER_B

NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)
IID, SID, LID, LIB = (uuid.uuid4() for _ in range(4))
AI = frozenset({"plant:read", "plant:write", "ai:use"})


def _client(monkeypatch, scopes=WRITE, llm=None):
    install_session(monkeypatch)
    c, who = client_for(jn.router, scopes=scopes)
    c.app.dependency_overrides[jn.get_job_notes_llm] = lambda: llm
    return c, who


def _summary(**kw):
    d = dict(id=SID, incident_id=IID, status="draft", origin="rules", language="en", draft_text="Fixed it.",
             body={"sentences": [{"text": "Fixed it.", "cites": ["e1"]}, "junk"]}, text=None, edited=False,
             confirmed_by_name=None, confirmed_at=None, library_item_id=None, line_id=LID, created_at=NOW)
    d.update(kw)
    return N(**d)


def test_brief_for_incident_and_work_order_without_and_with_ai(monkeypatch):
    inp, _, _ = _inputs()
    fake = FakeLLM([])
    c, who = _client(monkeypatch, scopes=READ, llm=fake)
    r = repo(monkeypatch, "job_notes", stop_for_incident="STOP", stop_for_work_order="WO", brief_inputs=inp)
    got = c.get(f"/incidents/{IID}/job-brief", params={"language": "es-MX"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["stop_kind"] == "incident" and body["language"] == "es" and body["records"] and fake.calls == []
    assert c.get(f"/work-orders/{IID}/job-brief").status_code == 200
    r.brief_inputs.assert_called_with(r.brief_inputs.call_args.args[0], "WO")
    who.current = principal(scopes=AI)                                       # AI allowed: the provider is asked
    c.get(f"/incidents/{IID}/job-brief")
    assert fake.calls
    assert c.get(f"/incidents/{IID}/job-brief", params={"language": "x" * 17}).status_code == 422
    assert c.get("/incidents/nope/job-brief").status_code == 422


def test_brief_of_another_tenants_stop_is_404(monkeypatch):
    c, who = _client(monkeypatch, scopes=READ)
    repo(monkeypatch, "job_notes", stop_for_incident=store.StoreNotFound("incident"),
         stop_for_work_order=store.StoreNotFound("work order"))
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/incidents/{IID}/job-brief").status_code == 404
    assert c.get(f"/work-orders/{IID}/job-brief").status_code == 404


def test_summary_view_present_missing_and_404(monkeypatch):
    c, who = _client(monkeypatch, scopes=READ)
    r = repo(monkeypatch, "job_notes", stop_for_incident=N(is_open=False), current=_summary(library_item_id=LIB))
    got = c.get(f"/incidents/{IID}/job-summary").json()
    assert got["stop_closed"] is True and got["summary"]["filed"] is True
    assert got["summary"]["line_main_href"] == f"/lines/{LID}/hub/{LIB}"
    assert got["summary"]["sentences"] == [{"text": "Fixed it.", "cites": ["e1"]}]       # junk entry skipped
    r.current.return_value = None
    r.stop_for_incident.return_value = N(is_open=True)
    assert c.get(f"/incidents/{IID}/job-summary").json() == {"incident_id": str(IID), "stop_closed": False, "summary": None}
    r.stop_for_incident.side_effect = store.StoreNotFound("incident")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/incidents/{IID}/job-summary").status_code == 404


def test_summary_out_labels():
    ai = jn.summary_out(_summary(origin="ai")).label
    rules = jn.summary_out(_summary(origin="rules")).label
    assert ai != rules
    done = jn.summary_out(_summary(status="confirmed", confirmed_by_name="Ana", edited=True, text="T",
                                   confirmed_at=NOW, library_item_id=LIB))
    assert done.label == "Confirmed by Ana (edited)" and done.filed
    assert jn.summary_out(_summary(status="confirmed", confirmed_by_name="Ana")).label == "Confirmed by Ana"
    assert jn.summary_out(_summary(line_id=None, library_item_id=LIB)).line_main_href is None


def test_event_detail_by_kind():
    e = lambda kind, **d: N(kind=kind, data=d)          # noqa: E731
    assert jn._event_detail(e("measurement", value=4.2, unit="bar")) == "4.2 bar"
    assert jn._event_detail(e("measurement", value=4.2, unit=None)) == "4.2"
    assert jn._event_detail(e("part_used", catalog="42EF", series="D2", qty=2)) == "42EF/D2 x2"
    assert jn._event_detail(e("part_used", catalog="42EF")) == "42EF x1"
    assert jn._event_detail(e("handover", **{"from": "Ana", "to": "Raj"})) == "from Ana to Raj"
    assert jn._event_detail(e("note")) == ""


def _events():
    t = NOW - timedelta(hours=2)
    return [N(id=uuid.uuid4(), ts=t, kind="note", text="Found the eye dirty", result=None, data={"author_name": "Ana"}, superseded_by=None),
            N(id=uuid.uuid4(), ts=t + timedelta(minutes=10), kind="part_used", text="", result=None,
              data={"catalog": "42EF", "qty": 1}, superseded_by=uuid.uuid4())]


def test_draft_summary_saves_and_returns_draft(monkeypatch):
    c, _ = _client(monkeypatch, scopes=WRITE)
    inc = N(title="Infeed jam", machine_name="Filler 1", fault_code="F231", started_at=NOW - timedelta(hours=3), resolved_at=NOW,
            fix_text="Cleaned the photo-eye")
    r = repo(monkeypatch, "job_notes", stop_for_incident=N(is_open=False), save_draft=_summary())
    repo(monkeypatch, "incidents", get=inc, list_events=_events())
    got = c.post(f"/incidents/{IID}/job-summary/draft", json={"language": "en"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["ai_status"] in ("ok", "not_configured") and body["summary"]["id"] == str(SID)
    assert r.save_draft.call_args.kwargs["origin"] == "rules" and r.save_draft.call_args.kwargs["language"] == "en"


def test_draft_with_no_events_saves_nothing(monkeypatch):
    c, _ = _client(monkeypatch, scopes=WRITE)
    inc = N(title="Jam", machine_name=None, fault_code=None, started_at=NOW - timedelta(hours=3), resolved_at=NOW, fix_text="")
    r = repo(monkeypatch, "job_notes", stop_for_incident=N(is_open=False), save_draft=_summary())
    repo(monkeypatch, "incidents", get=inc, list_events=[])
    got = c.post(f"/incidents/{IID}/job-summary/draft", json={}).json()
    assert got["summary"] is None and got["ai_status"] == "no_events"
    r.save_draft.assert_not_called()


def test_draft_errors_open_stop_missing_incident_bad_language(monkeypatch):
    c, who = _client(monkeypatch, scopes=WRITE)
    r = repo(monkeypatch, "job_notes", stop_for_incident=N(is_open=True))
    repo(monkeypatch, "incidents", get=None, list_events=[])
    assert c.post(f"/incidents/{IID}/job-summary/draft", json={}).status_code == 409
    assert c.post(f"/incidents/{IID}/job-summary/draft", json={"language": "x" * 17}).status_code == 422
    r.stop_for_incident.side_effect = store.StoreNotFound("incident")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.post(f"/incidents/{IID}/job-summary/draft", json={}).status_code == 404


def test_log_usage_records_and_never_fails(monkeypatch):
    from contextlib import contextmanager

    recorded = []

    @contextmanager
    def svc(engine):
        yield "svc"

    monkeypatch.setattr(store, "service_session", svc)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    monkeypatch.setattr(store, "llm_call_log", N(record=lambda s, **kw: recorded.append(kw)), raising=False)
    p = principal()
    jn._log_usage(p, "f", "m", N(input_tokens=1, output_tokens=2), 5)
    jn._log_usage(p, "f", None, N(input_tokens=1, output_tokens=2), 5)           # no model: nothing
    jn._log_usage(p, "f", "m", N(input_tokens=0, output_tokens=0), 5)            # no tokens: nothing
    assert len(recorded) == 1 and recorded[0]["tenant_id"] == p.tenant_id

    def boom(s, **kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(store, "llm_call_log", N(record=boom), raising=False)
    jn._log_usage(p, "f", "m", N(input_tokens=1, output_tokens=2), 5)            # swallowed


def test_get_llm_is_none_when_not_configured(monkeypatch):
    def nope():
        raise RuntimeError("no key")

    monkeypatch.setattr("ai.core.config.get_llm", nope)
    assert jn.get_job_notes_llm() is None
    monkeypatch.setattr("ai.core.config.get_llm", lambda: "llm")
    assert jn.get_job_notes_llm() == "llm"


def test_confirm_summary(monkeypatch):
    c, who = _client(monkeypatch, scopes=WRITE)
    r = repo(monkeypatch, "job_notes", confirm=_summary(status="confirmed", confirmed_by_name="Ana", text="Edited", edited=True))
    got = c.post(f"/job-summaries/{SID}/confirm", json={"your_name": "Ana", "text": "Edited"})
    assert got.status_code == 200 and got.json()["label"] == "Confirmed by Ana (edited)"
    assert r.confirm.call_args.kwargs == {"confirmed_by_name": "Ana", "text": "Edited"}
    assert c.post(f"/job-summaries/{SID}/confirm", json={"your_name": ""}).status_code == 422
    assert c.post(f"/job-summaries/{SID}/confirm", json={"your_name": "A", "text": ""}).status_code == 422
    assert c.post(f"/job-summaries/{SID}/confirm", json={"your_name": "A", "text": "x" * 4001}).status_code == 422
    r.confirm.side_effect = store.StoreNotFound("summary")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.post(f"/job-summaries/{SID}/confirm", json={"your_name": "A"}).status_code == 404
    r.confirm.side_effect = store.StoreInvalidTransition("already confirmed")
    assert c.post(f"/job-summaries/{SID}/confirm", json={"your_name": "A"}).status_code in (409, 422)
