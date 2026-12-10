"""Founder pipeline routes (brief 142): admin only, stage rules, auto-advance, deck counts, CSV, AI draft.
In-memory store fake; FakeLLM, no network."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from uuid import UUID

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse

from api.deps import get_llm_dep
from api.routes import pipeline as routes
from pipeline_fake import FakePipeline
from v3_harness import make_client, principal

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
ADMIN = principal(scopes=frozenset({"admin"}))
PLANT_USER = principal(scopes=frozenset({"plant:read", "plant:write", "review:write", "ai:use"}))
LOI, PLAN, STUDY = UUID(int=101), UUID(int=201), UUID(int=301)

BODY = {"organisation": "Synthetic Bottling Co", "kind": "plant", "person_name": "Sam Ortiz",
        "person_role": "Maintenance lead", "city": "Akron", "state": "OH", "source": "Ohio MEP intro",
        "notes": "Two filler lines", "next_action": "Call back", "next_action_on": "2026-12-11"}


@pytest.fixture
def env(monkeypatch):
    fake = FakePipeline(NOW)
    fake.lois[LOI] = {"loi_status": "draft", "loi_label": "Synthetic Bottling Co · Sam Ortiz"}
    fake.plans[PLAN] = {"plan_kind": "pilot", "plan_status": "proposed", "plan_label": "Synthetic Plant · pilot"}
    monkeypatch.setattr(routes, "_repo", lambda: fake)
    monkeypatch.setattr(routes, "admin_session", fake.session)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_pipeline_now] = lambda: NOW
    who.current = ADMIN
    return c, who, fake


def make(c, **kw) -> dict:
    r = c.post("/admin/pipeline/prospects", json={**BODY, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_only_platform_admins(env):
    c, who, _ = env
    pid = make(c)["id"]
    who.current = PLANT_USER
    for method, path in (("get", "/admin/pipeline/prospects"), ("get", "/admin/pipeline/summary"),
                         ("get", "/admin/pipeline/options"), ("get", "/admin/pipeline/export.csv"),
                         ("post", "/admin/pipeline/prospects"), ("post", "/admin/pipeline/import"),
                         ("get", f"/admin/pipeline/prospects/{pid}"),
                         ("post", f"/admin/pipeline/prospects/{pid}/draft"),
                         ("delete", f"/admin/pipeline/prospects/{pid}")):
        kw = {"json": BODY} if path.endswith("prospects") and method == "post" else (
            {"json": {"csv": "organisation,type\nA,plant\n"}} if path.endswith("import") else {})
        r = getattr(c, method)(path, **kw)
        assert r.status_code == 403, path


def test_create_edit_and_list(env):
    c, _, _ = env
    p = make(c)
    assert p["stage"] == "contacted" and p["stage_from_record"] is False and p["links"]["loi_id"] is None
    r = c.put(f"/admin/pipeline/prospects/{p['id']}", json={**BODY, "organisation": "Synthetic Bottling (Akron)"})
    assert r.status_code == 200 and r.json()["organisation"] == "Synthetic Bottling (Akron)"
    assert c.post("/admin/pipeline/prospects", json={**BODY, "kind": "customer"}).status_code == 422
    make(c, organisation="Synthetic MEP Centre", kind="manufacturing_group")
    page = c.get("/admin/pipeline/prospects?limit=1").json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    assert c.delete(f"/admin/pipeline/prospects/{p['id']}").status_code == 204
    assert c.get(f"/admin/pipeline/prospects/{p['id']}").status_code == 404


def test_stage_rules_by_hand(env):
    c, _, _ = env
    pid = make(c)["id"]
    r = c.post(f"/admin/pipeline/prospects/{pid}/stage", json={"stage": "conversation_held", "on": "2026-12-08"})
    assert r.status_code == 200 and r.json()["stage"] == "conversation_held"
    assert r.json()["conversation_on"] == "2026-12-08"
    # later stages are never typed
    assert c.post(f"/admin/pipeline/prospects/{pid}/stage", json={"stage": "loi_signed"}).status_code == 422
    r = c.post(f"/admin/pipeline/prospects/{pid}/not-now", json={"reason": "Budget frozen until Q3"})
    assert r.json()["stage"] == "not_now" and r.json()["not_now_reason"] == "Budget frozen until Q3"
    assert c.post(f"/admin/pipeline/prospects/{pid}/not-now", json={"reason": ""}).status_code == 422
    assert c.delete(f"/admin/pipeline/prospects/{pid}/not-now").json()["stage"] == "conversation_held"


def test_stage_moves_forward_when_linked_records_change(env):
    c, _, fake = env
    pid = make(c)["id"]
    r = c.put(f"/admin/pipeline/prospects/{pid}/links", json={"loi_id": str(LOI), "plan_id": str(PLAN)})
    assert r.status_code == 200 and r.json()["stage"] == "contacted"            # draft letter, proposed pilot
    assert r.json()["links"]["loi_label"] == "Synthetic Bottling Co · Sam Ortiz"
    get = lambda: c.get(f"/admin/pipeline/prospects/{pid}").json()             # noqa: E731

    fake.lois[LOI].update(loi_status="sent", loi_sent_at=NOW)                     # brief 135: marked sent
    assert get()["stage"] == "loi_sent" and get()["stage_from_record"] is True
    fake.lois[LOI].update(loi_status="signed", loi_signed_on=date(2026, 12, 20))   # signed
    assert get()["stage"] == "loi_signed"
    fake.plans[PLAN].update(plan_status="active")                                  # brief 116: pilot clock started
    assert get()["stage"] == "pilot_live"
    fake.studies[STUDY] = {"plan_id": PLAN, "case_study_status": "draft", "case_study_label": "Faster fixes"}
    assert get()["stage"] == "pilot_live" and get()["links"]["case_study_from_plan"] is True
    fake.studies[STUDY].update(case_study_status="approved", case_study_approved_at=NOW)   # brief 136: approved
    assert get()["stage"] == "case_study_approved"
    # a parked prospect with a signed letter is not "not now": the record wins
    c.post(f"/admin/pipeline/prospects/{pid}/not-now", json={"reason": "Changed jobs"})
    assert get()["stage"] == "case_study_approved"


def test_a_record_links_to_one_prospect_and_unlinks(env):
    c, _, _ = env
    a, b = make(c)["id"], make(c, organisation="Synthetic Dairy")["id"]
    assert c.put(f"/admin/pipeline/prospects/{a}/links", json={"loi_id": str(LOI)}).status_code == 200
    assert c.put(f"/admin/pipeline/prospects/{b}/links", json={"loi_id": str(LOI)}).status_code == 409
    assert c.put(f"/admin/pipeline/prospects/{b}/links", json={"loi_id": str(UUID(int=9))}).status_code == 404
    opts = c.get("/admin/pipeline/options").json()
    assert next(o for o in opts["lois"] if o["id"] == str(LOI))["linked_to"] == a
    # leaving a field out keeps it; null unlinks
    r = c.put(f"/admin/pipeline/prospects/{a}/links", json={"plan_id": str(PLAN)}).json()
    assert r["links"]["loi_id"] == str(LOI) and r["links"]["plan_id"] == str(PLAN)
    assert c.put(f"/admin/pipeline/prospects/{a}/links", json={"loi_id": None}).json()["links"]["loi_id"] is None


def test_summary_counts_from_records_and_due_this_week(env):
    c, _, fake = env
    a = make(c, next_action_on="2026-12-05", next_action="Overdue call")["id"]
    b = make(c, organisation="Synthetic Dairy", next_action_on="2026-12-30", next_action="Later")["id"]
    c.post(f"/admin/pipeline/prospects/{b}/stage", json={"stage": "conversation_held"})
    c.put(f"/admin/pipeline/prospects/{a}/links", json={"loi_id": str(LOI)})
    fake.lois[LOI].update(loi_status="signed", loi_sent_at=NOW, loi_signed_on=date(2026, 12, 9))
    s = c.get("/admin/pipeline/summary").json()
    assert s["counts"]["conversations_held"] == 2 and s["counts"]["lois_sent"] == 1
    assert s["counts"]["lois_signed"] == 1 and s["counts"]["pilots_live"] == 0
    assert s["deck_lines"][2] == "1 letter of intent signed" and s["deck_text"] == "\n".join(s["deck_lines"])
    assert [p["id"] for p in s["due"]] == [a] and s["due"][0]["overdue"] is True and s["due_days"] == 7
    assert s["today"] == "2026-12-09"


def test_csv_export_import_round_trip(env):
    c, _, _ = env
    make(c, notes="=1+1 is not a formula")
    p = make(c, organisation="Synthetic MEP Centre", kind="manufacturing_group", person_name=None)
    c.post(f"/admin/pipeline/prospects/{p['id']}/stage", json={"stage": "conversation_held"})
    r = c.get("/admin/pipeline/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    assert "'=1+1 is not a formula" in text
    # the same file into an empty pipeline gives the same prospects
    for x in c.get("/admin/pipeline/prospects").json()["items"]:
        c.delete(f"/admin/pipeline/prospects/{x['id']}")
    got = c.post("/admin/pipeline/import", json={"csv": text}).json()
    assert got["created"] == 2 and got["skipped"] == []
    items = sorted(c.get("/admin/pipeline/prospects").json()["items"], key=lambda i: i["organisation"])
    assert [(i["organisation"], i["kind"], i["stage"]) for i in items] == [
        ("Synthetic Bottling Co", "plant", "contacted"), ("Synthetic MEP Centre", "manufacturing_group",
                                                          "conversation_held")]
    assert items[0]["notes"] == "=1+1 is not a formula" and items[0]["next_action_on"] == "2026-12-11"
    again = c.post("/admin/pipeline/import", json={"csv": text}).json()
    assert again["created"] == 0 and len(again["skipped"]) == 2


def test_import_reports_bad_rows_and_typed_stages(env):
    c, _, _ = env
    text = "Organisation,Type,Stage\nSynthetic A,Plant,LOI signed\nSynthetic B,Customer,\n"
    got = c.post("/admin/pipeline/import", json={"csv": text}).json()
    assert got["created"] == 1 and got["items"][0]["stage"] == "conversation_held"
    assert got["notes"][0]["line"] == 2 and "linked" in got["notes"][0]["reason"]
    assert got["skipped"][0]["line"] == 3
    assert c.post("/admin/pipeline/import", json={"csv": "name\nA\n"}).status_code == 422


def test_ai_draft_is_shown_never_sent(env):
    c, _, _ = env
    pid = make(c)["id"]
    llm = FakeLLM([LLMResponse(text=json.dumps({"subject": "Filler stops", "body": "Hi Sam, the Ohio MEP team "
                                                "suggested I write about your two filler lines. A short call?"}))])
    c.app.dependency_overrides[get_llm_dep] = lambda: llm
    r = c.post(f"/admin/pipeline/prospects/{pid}/draft").json()
    assert r["status"] == "ok" and r["sent_by_racklore"] is False and "Sam" in r["body"]
    assert "Racklore never sends it" in r["label"]
    assert "Two filler lines" in llm.calls[0]["messages"][0].text


def test_ai_draft_without_a_provider(env):
    c, _, _ = env
    pid = make(c)["id"]
    r = c.post(f"/admin/pipeline/prospects/{pid}/draft").json()     # no provider configured in tests
    assert r["status"] == "not_configured" and r["body"] == ""
