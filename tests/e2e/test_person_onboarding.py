"""E2E (brief 228): onboarding on real Postgres with row-level security.

An admin imports the org, invites a department and gets one link per person that says who and why. A person accepts,
sees their own patch, asks for a change (the chart is not edited), skips and resumes, and step 3 ticks only when the
plant's records show it. The worker nudges at most twice; templates are seeded once; NPI starts a launch; a second
tenant sees nothing. Read-only toward plant systems. Skips without STORE_TEST_DATABASE_URL.
"""
from __future__ import annotations

import os
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.onboarding_person')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0228_person_onboarding.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        raw.execute("alter table auth.users add column if not exists email text")     # notification recipients
    yield eng
    eng.dispose()


CSV = """email,title,department,plant,manager_email,dotted_line,name
boss@x.example,Plant manager,plant_leadership,Akron,,,Maria
lead@x.example,Line lead,production,Akron,boss@x.example,,Lee
op@x.example,Operator,production,Akron,lead@x.example,,Olu
npi@x.example,NPI engineer,npi,Akron,boss@x.example,,Nia
"""


def test_invite_welcome_flow_nudges_templates_and_isolation(engine, monkeypatch):
    from api.routes import org as org_routes
    from api.routes import person_onboarding as routes
    from store import service_session, tenant_session, tenants
    from store import person_onboarding as ob
    from v3_harness import make_client, principal
    from worker import jobs_onboarding
    from worker.schedules.channels import MemorySinks

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "other", "boss", "lead", "op", "npi", "stranger", "plant", "line")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=k)
        for k in ("boss", "lead", "op", "npi", "stranger"):
            x("insert into auth.users (id, email) values (:u, :e)", u=ids[k], e=f"{k}@x.example")
        for k, tk in (("boss", "tenant"), ("stranger", "other")):
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[tk], u=ids[k])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=ids["tenant"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Filler line 1')", l=ids["line"],
          t=ids["tenant"], p=ids["plant"])

    for target in ("api.db.get_engine",):
        monkeypatch.setattr(target, lambda: engine)
    monkeypatch.setattr(org_routes, "get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    org_client, org_who = make_client(org_routes.router)
    client, who = make_client(routes.router)

    def as_(user: str, tenant: str = "tenant"):
        who.current = replace(principal(tenant=ids[tenant], user=ids[user]), email=f"{user}@x.example")
        return client

    def ok(response, status: int = 200):
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    org_who.current = replace(principal(tenant=ids["tenant"], user=ids["boss"]), email="boss@x.example")
    ok(org_client.post("/org/import/apply", json={"csv": CSV}))
    chart = ok(org_client.get("/org"))
    seats = {p["email"].split("@")[0]: p for p in chart["positions"]}
    ok(org_client.put(f"/org/positions/{seats['lead']['id']}/ownership",
                      json={"items": [{"kind": "line", "target_id": ids["line"]}]}), 204)

    # invite a whole department at once; the link says who and why
    batch = ok(as_("boss").post("/onboarding/invites", json={"department_key": "production"}), 201)
    assert sorted(i["reason"] for i in batch["invited"]) == [
        "Maria added you as Operator in Production", "Maria added you as line owner of Filler line 1"]
    links = {i["email"]: i["path"] for i in batch["invited"]}
    assert parse_qs(urlsplit(links["lead@x.example"]).query)["w"] == ["1"]
    ok(as_("boss").post("/onboarding/invites", json={"channel": "email"}), 409)   # no email channel yet

    token = unquote(urlsplit(links["lead@x.example"]).path.rsplit("/", 1)[1])
    with service_session(engine) as ss:
        tenants.accept_invite(ss, token, ids["lead"])

    view = ok(as_("lead").get("/me/onboarding"))
    assert view["in_chart"] and view["department_key"] == "production"
    assert [s["key"] for s in view["steps"]] == ["sign_in", "patch", "action", "numbers"]      # no goals proposed
    assert view["current"] == "patch" and [p["label"] for p in view["patch"]] == ["Filler line 1"]
    assert view["action"]["sample"] is True and view["action"]["href"] == "/try"               # no data yet
    assert all(n["value"] is None and n["feed_hint"] for n in view["numbers"])
    assert [t["key"] for t in view["templates"]] == ["shift_handover"]

    # a wrong patch is a change request; the chart is untouched
    after = ok(as_("lead").post("/me/onboarding/change-requests",
                                json={"kind": "line", "note": "I moved to line 2", "target_id": ids["line"]}), 201)
    assert after["open_requests"] == 1 and after["patch"] == view["patch"]
    requests = ok(as_("boss").get("/onboarding/change-requests"))
    assert [r["note"] for r in requests] == ["I moved to line 2"]
    ok(as_("lead").get("/onboarding/change-requests"), 403)

    # skip and resume
    assert ok(as_("lead").post("/me/onboarding/skip", json={"step": "patch"}))["current"] == "action"
    assert ok(as_("lead").get("/me/onboarding"))["current"] == "action"
    assert ok(as_("lead").post("/me/onboarding/skip", json={"step": "patch", "skipped": False}))["current"] == "patch"
    assert ok(as_("lead").post("/me/onboarding/confirm"))["current"] == "action"

    # step 3 ticks only from the plant's records
    stop = new()
    now = datetime.now(timezone.utc)
    with engine.begin() as c:
        c.execute(text("insert into downtime_event (id, tenant_id, line_id, natural_key, started_at, ended_at) values "
                       "(:i, :t, :l, 'k1', :a, :b)"), {"i": stop, "t": ids["tenant"], "l": ids["line"], "a": now, "b": now})
    view = ok(as_("lead").get("/me/onboarding"))
    assert view["action"]["sample"] is False and view["action"]["href"] == "/floor/stops"
    ok(as_("lead").post("/me/onboarding/action/confirm", json={"note": "trust me"}), 409)

    # nudges: the operator signed in and did nothing
    op_token = unquote(urlsplit(links["op@x.example"]).path.rsplit("/", 1)[1])
    with service_session(engine) as ss:
        tenants.accept_invite(ss, op_token, ids["op"])
    ok(as_("op").get("/me/onboarding"))
    sinks = MemorySinks()
    for days in (1, 3, 4, 6, 9, 30):
        jobs_onboarding.tick_all(engine, at=now + timedelta(days=days), sink_factory=sinks)
    with engine.begin() as c:
        sent = dict(c.execute(text("select cast(person_id as text), nudges_sent from onboarding_person "
                                   "where tenant_id = :t"), {"t": ids["tenant"]}).all())
        inbox = c.execute(text("select count(*) from notification_delivery where user_id = :u and channel = 'in_app'"),
                          {"u": ids["op"]}).scalar()
    assert sent[ids["op"]] == 2 and inbox == 2

    with engine.begin() as c:
        c.execute(text("insert into stop_reason (id, tenant_id, stop_id, reason_id, reason_label, assigned_by) values "
                       "(:i, :t, :s, 'jam', 'Jam', :u)"), {"i": new(), "t": ids["tenant"], "s": stop, "u": ids["lead"]})
    view = ok(as_("lead").get("/me/onboarding"))
    assert view["action"]["done"] is True and view["current"] == "numbers"
    assert ok(as_("lead").post("/me/onboarding/numbers/seen"))["current"] is None

    status = {p["name"]: p for p in ok(as_("boss").get("/onboarding/status"))}
    assert status["Lee"]["step3"] and status["Olu"]["signed_in"] and not status["Olu"]["step3"]
    assert {p["name"] for p in ok(as_("lead").get("/onboarding/status"))} == {"Olu"}     # only my subtree
    funnel = {r["department_key"]: r for r in ok(as_("boss").get("/onboarding/funnel"))}
    assert (funnel["production"]["signed_in"], funnel["production"]["step3_24h"]) == (2, 1)
    ok(as_("lead").get("/onboarding/funnel"), 403)

    # champions and templates: seeded once, edits kept
    champ = {"plant_id": ids["plant"], "department_key": "production", "person_id": ids["lead"]}
    ok(as_("op").put("/onboarding/champions", json=champ), 403)
    ok(as_("boss").put("/onboarding/champions", json=champ))
    panel = ok(as_("lead").get("/me/onboarding"))["champion"]
    assert [p["department_key"] for p in panel] == ["production"] and len(panel[0]["people"]) == 2
    url = f"/plants/{ids['plant']}/onboarding-templates"
    assert len(ok(as_("boss").get(url))) == 7
    edit = {"title": "Akron handover", "sections": [{"title": "Line", "items": ["Open stops"]}]}
    ok(as_("lead").put(f"{url}/shift_handover", json=edit))                              # the champion may
    ok(as_("op").put(f"{url}/shift_handover", json=edit), 403)
    again = {t["key"]: t for t in ok(as_("boss").get(url))}
    assert len(again) == 7 and again["shift_handover"]["title"] == "Akron handover"

    # NPI starts a launch from the template: the gate review and the 18 PPAP elements
    batch = ok(as_("boss").post("/onboarding/invites", json={"department_key": "npi"}), 201)
    npi_token = unquote(urlsplit(batch["invited"][0]["path"]).path.rsplit("/", 1)[1])
    with service_session(engine) as ss:
        tenants.accept_invite(ss, npi_token, ids["npi"])
    ok(as_("npi").get("/me/onboarding"))
    launched = ok(as_("npi").post("/me/onboarding/launch", json={"product": "Cap 2", "your_name": "Nia"}), 201)
    assert launched["action"]["done"] is True
    with tenant_session(engine, ids["tenant"], ids["boss"]) as s:
        kinds = dict(s.conn.execute(text("select kind_key, count(*) from department_work group by kind_key")).all())
        assert kinds == {"gate_review": 1, "ppap_item": 18}
        assert len(ob.champions(s)) == 1

    # another company sees nothing
    assert ok(as_("stranger", "other").get("/onboarding/status")) == []
    assert ok(client.get("/onboarding/champions")) == []
    assert ok(client.get("/onboarding/change-requests")) == []
