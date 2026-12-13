"""IT review and the pilot clock (brief 116) on in-memory stores. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app, next to the plans
router (brief 115) that starts the pilot. The real repository is covered in packages/store/tests/test_it_review_db.py.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from it_review_fake import install

from api.routes import it_review as routes
from api.routes import plans as plan_routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_B, install_fake_store, make_client, principal

SCOPES = frozenset({"plant:read", "plant:write"})
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)
ALL_TICKED = [c.key for c in routes.CHECKLIST]


class Clock:
    def __init__(self):
        self.now = NOW

    @property
    def today(self):
        return self.now.date()


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(plan_routes, "load_view", lambda *a, **k: None)   # needs a real database (brief 184)
    plans, reviews = install(monkeypatch, db)
    client, who = make_client(plan_routes.router, routes.router)
    clock = Clock()
    ov = client.app.dependency_overrides
    ov[plan_routes.get_plans_today] = lambda: clock.today
    ov[routes.get_review_today] = lambda: clock.today
    ov[routes.get_review_now] = lambda: clock.now
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, None)
    plant = db.insert(s, "plant", name="Plant North")
    line = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    r = client.post(f"/plants/{plant.id}/pilot", json={
        "line_id": str(line.id), "start_date": "2027-01-04",
        "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "mttr_repeat_faults"}]})
    assert r.status_code == 201, r.text
    return {"c": client, "who": who, "clock": clock, "plan": r.json()["plan"]["id"], "reviews": reviews}


def send(env, **body):
    r = env["c"].post(f"/plans/{env['plan']}/it-review/send", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def token_of(admin):
    return admin["link"].removeprefix("/it-review/")


def test_sending_the_pack_holds_the_clock_until_it_approves(env):
    c = env["c"]
    a = send(env, reviewer_name="Ida IT", reviewer_email="ida@plant.example")
    assert a["review"]["status"] == "pack_sent" and a["link"].startswith("/it-review/")
    assert a["clock"]["stage"] == "it_review" and a["clock"]["clock_started"] is False
    assert a["clock"]["days_left"] is None and a["clock"]["results_due"] is None
    plan = c.get(f"/plans/{env['plan']}").json()["plan"]
    assert plan["status"] == "proposed"
    clock = c.get(f"/plans/{env['plan']}/clock").json()
    assert clock["stages"] == ["proposed", "it_review", "active", "results", "decision"]
    assert "starts when IT approves" in clock["message"]


def test_reviewer_sees_the_pack_and_read_only_proof_without_logging_in(env):
    t = token_of(send(env))
    env["who"].current = None                               # the public routes take no principal at all
    r = env["c"].get(f"/public/it-review/{t}")
    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["plant_name"], j["line_name"], j["status"]) == ("Plant North", "Filler line 1", "pack_sent")
    assert {s["key"] for s in j["pack"]} == {"data_flow", "read_only", "storage", "deployment", "sub_processors",
                                              "export_deletion"}
    assert all(s["doc"].startswith("docs/security/") for s in j["pack"])
    sources = {p["source"]: p for p in j["permissions"]}
    assert set(sources) == {"File upload", "OPC UA", "SQL database", "Historian (PI Web API, Canary)"}
    assert all(p["we_never"] for p in j["permissions"])
    assert "write a value" in sources["OPC UA"]["we_never"]
    assert "SELECT" in sources["SQL database"]["we_ask_for"]
    assert "read token" in sources["Historian (PI Web API, Canary)"]["we_ask_for"]
    assert len(j["checklist"]) == 6 and "30-day pilot" in j["clock_message"]
    assert "reviewer_email" not in r.text and "asked_by_email" not in r.text   # no addresses on the public page


def test_question_answer_approve_starts_the_clock_and_day_25_report(env):
    c, clock = env["c"], env["clock"]
    t = token_of(send(env, reviewer_name="Ida IT"))
    q = c.post(f"/public/it-review/{t}/questions", json={"question": "Which inbound ports?", "name": "Ida IT",
                                                         "email": "ida@plant.example"})
    assert q.status_code == 201 and q.json()["status"] == "questions"
    admin = c.get(f"/plans/{env['plan']}/it-review").json()
    assert admin["open_questions"] == 1 and admin["questions"][0]["asked_by_email"] == "ida@plant.example"
    qid = admin["questions"][0]["id"]
    ans = c.post(f"/plans/{env['plan']}/it-review/questions/{qid}/answer",
                 json={"answer": "None. The collector connects out on 443 only.", "answered_by": "Pat Admin",
                       "doc_links": ["docs/security/data-flow.md"]})
    assert ans.status_code == 200 and ans.json()["answered_by"] == "Pat Admin"
    pub = c.get(f"/public/it-review/{t}").json()
    assert pub["questions"][0]["answer"].startswith("None.") and pub["questions"][0]["doc_links"] == [
        "docs/security/data-flow.md"]

    # a week later IT approves: day 1 is the approval day
    clock.now = NOW + timedelta(days=7)
    ok = c.post(f"/public/it-review/{t}/decision", json={"decision": "approved", "name": "Ida IT",
                                                         "checklist": ALL_TICKED})
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "approved"
    # the link still shows the outcome, but takes no more questions or decisions
    assert c.get(f"/public/it-review/{t}").json()["status"] == "approved"
    assert c.post(f"/public/it-review/{t}/questions", json={"question": "?", "name": "Ida"}).status_code == 409
    cl = c.get(f"/plans/{env['plan']}/clock").json()
    assert (cl["stage"], cl["start"], cl["end"], cl["results_due"], cl["day"], cl["days_left"]) == (
        "active", "2027-01-11", "2027-02-09", "2027-02-04", 1, 30)
    detail = c.get(f"/plans/{env['plan']}").json()
    assert (detail["plan"]["status"], detail["plan"]["start_date"], detail["results_due"]) == (
        "active", "2027-01-11", "2027-02-04")

    # day 25
    clock.now = NOW + timedelta(days=7 + 24)
    cl = c.get(f"/plans/{env['plan']}/clock").json()
    assert (cl["stage"], cl["day"], cl["days_left"]) == ("results", 25, 6)
    assert c.get(f"/plans/{env['plan']}/results.pdf").status_code == 200

    # the link has expired by now (14 days); the review stays on record for the plant
    assert c.get(f"/public/it-review/{t}").status_code == 410
    assert c.get(f"/plans/{env['plan']}/it-review").json()["review"]["reviewer_name"] == "Ida IT"


def test_approval_needs_every_checklist_item_and_a_decline_needs_a_reason(env):
    c = env["c"]
    t = token_of(send(env))
    r = c.post(f"/public/it-review/{t}/decision", json={"decision": "approved", "name": "Ida", "checklist": ALL_TICKED[:2]})
    assert r.status_code == 422
    r = c.post(f"/public/it-review/{t}/decision", json={"decision": "approved", "name": "Ida",
                                                        "checklist": [*ALL_TICKED, "nope"]})
    assert r.status_code == 422
    assert c.post(f"/public/it-review/{t}/decision", json={"decision": "declined", "name": "Ida"}).status_code == 422
    r = c.post(f"/public/it-review/{t}/decision", json={"decision": "declined", "name": "Ida",
                                                        "notes": "We need the on-site option."})
    assert r.status_code == 200 and r.json()["status"] == "declined"
    cl = c.get(f"/plans/{env['plan']}/clock").json()
    assert cl["stage"] == "it_review" and not cl["clock_started"] and "declined" in cl["message"]
    again = send(env)                                     # re-send after answering: a new link, the old one fails
    assert again["review"]["status"] == "pack_sent" and token_of(again) != t
    assert c.get(f"/public/it-review/{t}").status_code == 403


def test_token_expiry_rotation_tampering_and_revocation(env):
    c, clock = env["c"], env["clock"]
    a = send(env, expires_in_days=3)
    t = token_of(a)
    assert c.get(f"/public/it-review/{t}").status_code == 200
    clock.now = NOW + timedelta(days=3)                   # expired at the second it was set to
    r = c.get(f"/public/it-review/{t}")
    assert r.status_code == 410 and "expired" in r.json()["error"]["message"]
    assert c.get(f"/plans/{env['plan']}/it-review").json()["link"] is None
    clock.now = NOW
    rid, exp, sig = t.split(".")
    assert c.get(f"/public/it-review/{rid}.{int(exp) + 86400}.{sig}").status_code == 403    # longer expiry: bad sig
    assert c.get(f"/public/it-review/{rid}.{exp}.{'0' * 64}").status_code == 403
    assert c.get("/public/it-review/not-a-token").status_code == 422
    t2 = token_of(send(env))                              # rotating the link kills the old one
    assert c.get(f"/public/it-review/{t}").status_code == 403 and c.get(f"/public/it-review/{t2}").status_code == 200
    stop = c.delete(f"/plans/{env['plan']}/it-review/link")
    assert stop.status_code == 200 and stop.json()["link"] is None
    assert c.get(f"/public/it-review/{t2}").status_code == 403
    assert c.post(f"/plans/{env['plan']}/it-review/send", json={"expires_in_days": 31}).status_code == 422


def test_no_review_needed_starts_the_clock_today(env):
    c, clock = env["c"], env["clock"]
    clock.now = NOW + timedelta(days=2)
    r = c.post(f"/plans/{env['plan']}/it-review/not-needed", json={"by_name": "Pat Admin"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["review"]["status"], j["review"]["not_needed"], j["review"]["reviewer_name"]) == ("approved", True, "Pat Admin")
    assert (j["clock"]["stage"], j["clock"]["start"], j["clock"]["days_left"]) == ("active", "2027-01-06", 30)
    assert c.post(f"/plans/{env['plan']}/it-review/send", json={}).status_code == 409   # already running


def test_a_pilot_started_before_it_reviews_existed_keeps_its_dates(env):
    env["c"].post(f"/plans/{env['plan']}/status", json={"status": "active"})
    cl = env["c"].get(f"/plans/{env['plan']}/clock").json()
    assert (cl["stage"], cl["review_status"], cl["start"], cl["days_left"]) == ("active", None, "2027-01-04", 30)


def test_another_tenant_cannot_see_or_answer(env):
    c, who = env["c"], env["who"]
    t = token_of(send(env))
    c.post(f"/public/it-review/{t}/questions", json={"question": "Where is data stored?", "name": "Ida"})
    qid = c.get(f"/plans/{env['plan']}/it-review").json()["questions"][0]["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get(f"/plans/{env['plan']}/it-review").status_code == 404
    assert c.get(f"/plans/{env['plan']}/clock").status_code == 404
    assert c.post(f"/plans/{env['plan']}/it-review/send", json={}).status_code == 404
    assert c.post(f"/plans/{env['plan']}/it-review/questions/{qid}/answer", json={"answer": "x"}).status_code == 404


def test_read_scope_cannot_send_or_answer(env):
    env["who"].current = principal(scopes=frozenset({"plant:read"}))
    assert env["c"].post(f"/plans/{env['plan']}/it-review/send", json={}).status_code == 403
    assert env["c"].get(f"/plans/{env['plan']}/clock").status_code == 200


def test_links_need_a_secret_in_production(monkeypatch):
    assert routes.link_secret({"APP_ENV": "prod"}) is None
    assert routes.link_secret({"APP_ENV": "test"}) == routes.DEV_LINK_SECRET
    assert routes.link_secret({"IT_REVIEW_LINK_SECRET": "s3"}) == "s3"
    assert routes.link_secret({"EXPORT_LINK_SECRET": "e"}) == "e"


def test_answer_rejects_links_outside_the_docs(env):
    c = env["c"]
    t = token_of(send(env))
    c.post(f"/public/it-review/{t}/questions", json={"question": "Q?", "name": "Ida"})
    qid = c.get(f"/plans/{env['plan']}/it-review").json()["questions"][0]["id"]
    r = c.post(f"/plans/{env['plan']}/it-review/questions/{qid}/answer",
               json={"answer": "See this", "doc_links": ["javascript:alert(1)"]})
    assert r.status_code == 422
