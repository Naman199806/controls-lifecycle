"""Coverage for api.routes.person_onboarding on a real Postgres with RLS (the route is built on raw SQL and the org
chart, so a stand-in would test the stand-in). Skips without STORE_TEST_DATABASE_URL. Synthetic data only.

Error ways: not in the chart (409), no department (409), no email channel (409), forbidden (403), bad body (422),
unknown ids (404) and another company seeing nothing."""
from __future__ import annotations

import os
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[3]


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
        raw.execute("alter table auth.users add column if not exists email text")
    yield eng
    eng.dispose()


CSV = """email,title,department,plant,manager_email,dotted_line,name
boss@y.example,Plant manager,plant_leadership,Akron,,,Maria
ctl@y.example,Controls engineer,controls,Akron,boss@y.example,,Cleo
qa@y.example,Quality tech,quality,Akron,boss@y.example,,Quin
npi@y.example,NPI engineer,npi,Akron,boss@y.example,,Nia
nodata@y.example,Staff,,Akron,boss@y.example,,Nodept
new@y.example,Maintenance tech,maintenance,Akron,boss@y.example,,Newt
"""


@pytest.fixture(scope="module")
def world(engine):
    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "other", "boss", "ctl", "qa", "npi", "nodata", "ghost", "stranger", "plant", "line",
                              "other_plant")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=f"cov-{k}")
        for k in ("boss", "ctl", "qa", "npi", "nodata", "ghost", "stranger"):
            x("insert into auth.users (id, email) values (:u, :e)", u=ids[k], e=f"{k}@y.example")
        for k, tk in (("boss", "tenant"), ("stranger", "other")):
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[tk], u=ids[k])
        for k in ("ctl", "qa", "npi", "nodata", "ghost"):
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')", t=ids["tenant"], u=ids[k])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=ids["tenant"])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Elsewhere')", p=ids["other_plant"], t=ids["other"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Filler line 1')", l=ids["line"],
          t=ids["tenant"], p=ids["plant"])
    return ids


@pytest.fixture
def api(engine, world, monkeypatch):
    from api.routes import org as org_routes
    from api.routes import person_onboarding as routes
    from cov267_api import make_client
    from v3_harness import principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    monkeypatch.setattr(org_routes, "get_engine", lambda: engine)
    client, who = make_client(routes.router)
    org_client, org_who = make_client(org_routes.router)
    ids = world

    def as_(user, tenant="tenant", scopes=None):
        kw = {} if scopes is None else {"scopes": scopes}
        who.current = replace(principal(tenant=ids[tenant], user=ids[user], **kw), email=f"{user}@y.example")
        return client

    def seed_chart():
        org_who.current = replace(principal(tenant=ids["tenant"], user=ids["boss"]), email="boss@y.example")
        r = org_client.post("/org/import/apply", json={"csv": CSV})
        assert r.status_code == 200, r.text

    return as_, seed_chart, org_client, org_who


def ok(r, status=200):
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def test_a_person_who_is_not_in_the_chart_gets_the_short_flow_and_409s(api):
    as_, seed, _, _ = api
    seed()
    view = ok(as_("ghost").get("/me/onboarding"))
    assert view["in_chart"] is False and view["current"] is None and view["patch"] == [] and view["action"] is None
    assert view["name"] == "ghost@y.example"
    for method, url, body in (("post", "/me/onboarding/confirm", None), ("post", "/me/onboarding/numbers/seen", None),
                              ("post", "/me/onboarding/skip", {"step": "patch"}),
                              ("post", "/me/onboarding/change-requests", {"kind": "line", "note": "x"}),
                              ("post", "/me/onboarding/action/confirm", {}),
                              ("post", "/me/onboarding/launch", {"product": "P", "your_name": "G"})):
        r = getattr(as_("ghost"), method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 409, (url, r.text)


def test_body_validation_and_scopes(api):
    as_, seed, _, _ = api
    seed()
    c = as_("ctl")
    assert c.post("/me/onboarding/skip", json={"step": "nope"}).status_code == 422
    assert c.post("/me/onboarding/change-requests", json={"kind": "galaxy", "note": "x"}).status_code == 422
    assert c.post("/me/onboarding/change-requests", json={"kind": "line", "note": ""}).status_code == 422
    assert c.post("/me/onboarding/launch", json={"product": "", "your_name": "A"}).status_code == 422
    assert c.post("/onboarding/invites", json={"channel": "pigeon"}).status_code == 422
    assert c.post(f"/onboarding/change-requests/{uuid.uuid4()}", json={"status": "maybe"}).status_code == 422
    assert c.put("/onboarding/champions", json={"plant_id": "x", "department_key": "npi"}).status_code == 422
    c = as_("ctl", scopes=frozenset({"ingest:write"}))
    assert c.get("/me/onboarding").status_code == 403
    assert c.get("/onboarding/status").status_code == 403
    c = as_("ctl", scopes=frozenset({"plant:read"}))
    assert c.post("/me/onboarding/launch", json={"product": "P", "your_name": "A"}).status_code == 403
    assert c.post("/onboarding/invites", json={}).status_code == 403
    assert c.put("/onboarding/champions", json={"plant_id": str(uuid.uuid4()), "department_key": "npi"}).status_code == 403


def test_no_department_has_no_action_to_confirm(api):
    as_, seed, _, _ = api
    seed()
    view = ok(as_("nodata").get("/me/onboarding"))
    assert view["in_chart"] is True and view["department_key"] is None and view["action"] is None
    assert as_("nodata").post("/me/onboarding/action/confirm", json={"note": "x"}).status_code == 409


def test_controls_and_quality_actions_numbers_and_sample_confirm(api, engine, world):
    as_, seed, _, _ = api
    seed()
    ctl = ok(as_("ctl").get("/me/onboarding"))
    assert ctl["department_key"] == "controls" and ctl["action"]["sample"] is True and ctl["action"]["href"] == "/try"
    assert ctl["numbers"] and all(n["feed_href"] for n in ctl["numbers"])
    done = ok(as_("ctl").post("/me/onboarding/action/confirm", json={"note": ""}))   # on the sample line a note is not needed
    assert done["action"]["done"] is True
    assert ok(as_("ctl").post("/me/onboarding/confirm"))["steps"][1]["status"] == "done"
    assert ok(as_("ctl").post("/me/onboarding/numbers/seen"))["current"] is None


def test_confirm_with_real_data_needs_a_note(api, engine, world):
    as_, seed, _, _ = api
    seed()
    as_("boss").get("/me/onboarding")
    with engine.begin() as c:
        c.execute(text("insert into machine (id, tenant_id, line_id, name) values (:m, :t, :l, 'Capper')"),
                  {"m": str(uuid.uuid4()), "t": world["tenant"], "l": world["line"]})
        c.execute(text("insert into downtime_event (id, tenant_id, line_id, natural_key, started_at, ended_at) values "
                       "(:i, :t, :l, :k, now(), now())"), {"i": str(uuid.uuid4()), "t": world["tenant"], "l": world["line"],
                                                           "k": str(uuid.uuid4())})
    view = ok(as_("qa").get("/me/onboarding"))
    assert view["department_key"] == "quality" and view["action"]["sample"] is False
    assert as_("qa").post("/me/onboarding/action/confirm", json={"note": "x"}).status_code == 409   # shown by records
    assert as_("boss").post("/me/onboarding/action/confirm", json={"note": "   "}).status_code == 422
    done = ok(as_("boss").post("/me/onboarding/action/confirm", json={"note": "Reviewed Production"}))
    assert done["action"]["done"] is True


def test_bug_launch_before_first_visit_still_ticks_step3_and_is_idempotent(api, engine, world):
    as_, seed, _, _ = api
    seed()
    r = as_("ctl").post("/me/onboarding/launch", json={"product": "Cap", "your_name": "C"})
    assert r.status_code == 403
    first = ok(as_("npi").post("/me/onboarding/launch", json={"product": "Cap 9", "your_name": "Nia"}), 201)
    assert first["action"]["done"] is True      # even when the launch is the first thing they do (test_bug_...)
    ok(as_("npi").post("/me/onboarding/launch", json={"product": "Cap 9", "your_name": "Nia"}), 201)
    with engine.begin() as c:
        n = c.execute(text("select count(*) from department_work where tenant_id = :t and details ->> 'launch' = 'Cap 9' "
                           "and kind_key = 'gate_review'"), {"t": world["tenant"]}).scalar()
    assert n == 1


def test_invites_email_channel_filters_and_isolation(api, engine, world):
    as_, seed, _, _ = api
    seed()
    assert as_("boss").post("/onboarding/invites", json={"channel": "email"}).status_code == 409
    with engine.begin() as c:
        c.execute(text("insert into notification_channel (tenant_id, channel, enabled, config, tested_at) values "
                       "(:t, 'email', true, cast(:cfg as jsonb), now()) on conflict (tenant_id, channel) do update "
                       "set enabled = true"),
                  {"t": world["tenant"], "cfg": '{"host": "smtp.example.com", "port": 587, "sender": "no-reply@y.example"}'})
    batch = ok(as_("boss").post("/onboarding/invites", json={"channel": "email", "department_key": "maintenance"}), 201)
    assert batch["emailed"] is True and [i["email"] for i in batch["invited"]] == ["new@y.example"] and batch["no_email"] == 0
    with engine.begin() as c:
        queued = c.execute(text("select count(*) from onboarding_outbox where tenant_id = :t and email = 'new@y.example'"),
                           {"t": world["tenant"]}).scalar()
    assert queued == 1
    by_plant = ok(as_("boss").post("/onboarding/invites", json={"plant_id": str(uuid.uuid4())}), 201)
    assert by_plant["invited"] == []
    assert as_("ctl").post("/onboarding/invites", json={}).status_code == 403             # admin only
    assert ok(as_("stranger", "other").post("/onboarding/invites", json={}), 201)["invited"] == []
    assert ok(as_("stranger", "other").get("/onboarding/status")) == []


def test_change_requests_resolve_and_isolation(api, world):
    as_, seed, _, _ = api
    seed()
    ok(as_("ctl").post("/me/onboarding/change-requests", json={"kind": "machine", "note": "Wrong cell", "target_label": "Capper"}), 201)
    rid = next(r["id"] for r in ok(as_("boss").get("/onboarding/change-requests")) if r["note"] == "Wrong cell")
    assert as_("ctl").post(f"/onboarding/change-requests/{rid}", json={"status": "done"}).status_code == 403
    assert as_("stranger", "other").post(f"/onboarding/change-requests/{rid}", json={"status": "done"}).status_code == 404
    assert as_("boss").post(f"/onboarding/change-requests/{rid}", json={"status": "done"}).status_code == 204
    assert as_("boss").post(f"/onboarding/change-requests/{rid}", json={"status": "dismissed"}).status_code == 404
    assert all(r["id"] != rid for r in ok(as_("boss").get("/onboarding/change-requests")))
    assert ok(as_("stranger", "other").get("/onboarding/change-requests")) == []


def test_champions_and_templates_errors(api, world):
    as_, seed, _, _ = api
    seed()
    plant = world["plant"]
    assert as_("boss").put("/onboarding/champions", json={"plant_id": plant, "department_key": "galaxy",
                                                           "person_id": str(uuid.uuid4())}).status_code == 404
    assert as_("boss").put("/onboarding/champions", json={"plant_id": plant, "department_key": "npi",
                                                           "person_id": str(uuid.uuid4())}).status_code == 404
    assert as_("boss").put("/onboarding/champions", json={"plant_id": str(uuid.uuid4()), "department_key": "npi"}).status_code == 404
    assert ok(as_("boss").put("/onboarding/champions", json={"plant_id": plant, "department_key": "npi"})) == []
    assert ok(as_("stranger", "other").get("/onboarding/champions")) == []
    url = f"/plants/{plant}/onboarding-templates"
    assert as_("boss").get(f"/plants/{uuid.uuid4()}/onboarding-templates").status_code == 404
    assert as_("stranger", "other").get(url).status_code == 404
    body = {"title": "T", "sections": [{"title": "S", "items": ["a"]}]}
    assert as_("boss").put(f"{url}/not_a_template", json=body).status_code == 404
    assert as_("boss").put(f"{url}/shift_handover", json={"title": "T", "sections": []}).status_code == 422
    assert as_("ctl").put(f"{url}/shift_handover", json=body).status_code == 403
    assert as_("stranger", "other").put(f"{url}/shift_handover", json=body).status_code == 404


# =====================================================================================================================
# Without a database: the same routes over an in-memory chart and an in-memory store.person_onboarding, so the route
# code (flow, 409/403/422/404 refusals, invites, templates) is measured on every run.
# =====================================================================================================================

from contextlib import contextmanager  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from types import SimpleNamespace as N  # noqa: E402

import store  # noqa: E402
from store import org as store_org_mod  # noqa: E402
from store import person_onboarding as ob_mod  # noqa: E402
from store.errors import StoreNotFound  # noqa: E402
from store.org import Department, DottedLine, OrgSnapshot, Ownership, Person, Position  # noqa: E402

T_A, T_B = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000b2"
PLANT = "11111111-1111-1111-1111-111111111111"
LINE_ID = "22222222-2222-2222-2222-222222222222"
U = {k: f"00000000-0000-0000-0000-{i:012d}" for i, k in enumerate(
    ("boss", "lead", "ctl", "npi", "none", "ghost", "stranger", "champ"), start=1)}
NOW_ = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)


def _org():
    depts = [Department(f"dept-{k}", k, k.title(), "company", None, False)
             for k, _ in store_org_mod.DEPARTMENTS]
    seats = [("boss", "plant_leadership", None), ("lead", "production", "boss"), ("ctl", "controls", "boss"),
             ("npi", "npi", "boss"), ("none", None, "boss"), ("champ", "production", "boss")]
    positions = [Position(f"p-{k}", U[k], f"{k} title", f"dept-{d}" if d else None, PLANT, "individual",
                          f"p-{b}" if b else None) for k, d, b in seats]
    return OrgSnapshot(
        departments=depts, positions=positions, dotted=[],
        ownerships=[Ownership("p-lead", "line", LINE_ID), Ownership("p-ctl", "line", LINE_ID)],
        people={U[k]: Person(U[k], k.title(), f"{k}@z.example", joined=k == "boss") for k, _, _ in seats},
        project_owners={}, admins={U["boss"]})


class FakeOb:
    """Mirrors the store.person_onboarding functions the routes call; per-tenant state, the real pure functions stay real."""

    def __init__(self):
        self.recs, self.requests, self.champs, self.invites, self.outbox, self.data = {}, {}, {}, [], [], {}
        self.templates_ = {}
        self.work = []
        self.order = []

    def sign_in(self, s):
        self.order.append("sign_in")
        if str(s.user_id) not in {u for u in U.values() if u != U["ghost"] and u != U["stranger"]}:
            return {}
        return self.recs.setdefault((s.tenant_id, str(s.user_id)), {
            "confirmed_at": None, "numbers_seen_at": None, "skipped": [], "invite_reason": None, "step3_done_at": None})

    def _r(self, s):
        return self.sign_in(s)

    def refresh_step3(self, s, uid, key):
        return self.recs.get((s.tenant_id, uid), {}).get("step3_done_at")

    def goals_to_answer(self, s):
        return [{"id": "g1", "title": "Cut jams", "unit": "min", "baseline": 10.0, "target": 5.0, "due": NOW_.date()}] \
            if str(s.user_id) == U["ctl"] else []

    def goals_answered(self, s):
        return False

    def templates(self, s, plant_id):
        return [{"key": "shift_handover", "department_key": "production", "title": "Handover",
                 "sections": [{"title": "Line", "items": ["Stops"]}]},
                {"key": "launch_apqp_ppap", "department_key": "npi", "title": "Launch",
                 "sections": [{"title": "Phases", "items": ["Phase 1"]}, {"title": "PPAP", "items": ["Design records", "Control plan"]}]}]

    def champions(self, s):
        return [c for (t, _), c in self.champs.items() if t == s.tenant_id]

    def people_status(self, s, org=None):
        return [{"person_id": p.person_id, "name": org.people[p.person_id].name, "email": None, "joined": True,
                 "title": p.title, "department_key": org.department_of(p.person_id).key if org.department_of(p.person_id) else None,
                 "department": "D", "plant_id": p.plant_id, "invited_at": NOW_ if p.person_id == U["lead"] else None,
                 "signed_in_at": NOW_, "step3_done_at": NOW_ if p.person_id == U["lead"] else None, "nudges_sent": 0,
                 "last_nudge_at": None} for p in org.positions if p.person_id]

    def confirm_patch(self, s):
        self._r(s)["confirmed_at"] = NOW_

    def see_numbers(self, s):
        self._r(s)["numbers_seen_at"] = NOW_

    def set_skipped(self, s, step, skipped):
        r = self._r(s)
        r["skipped"] = [x for x in r["skipped"] if x != step] + ([step] if skipped else [])

    def request_change(self, s, **kw):
        self.requests[len(self.requests) + 1] = (s.tenant_id, kw)
        return "id"

    def change_requests(self, s):
        if str(s.user_id) != U["boss"]:
            raise store.StoreNotFound("x")
        return [{"id": str(i), "person_id": U["lead"], "name": "Lead", "kind": v[1]["kind"], "target_label": "",
                 "note": v[1]["note"], "created_at": NOW_} for i, v in self.requests.items() if v[0] == s.tenant_id]

    def resolve_change_request(self, s, rid, status):
        if rid.int == 0:
            raise StoreNotFound("change request not found")

    def set_champion(self, s, plant_id, key, person_id):
        if person_id is None:
            self.champs.pop((s.tenant_id, key), None)
            return
        self.champs[(s.tenant_id, key)] = {"plant_id": str(plant_id), "department_key": key, "person_id": person_id, "name": "C"}

    def save_template(self, s, plant_id, key, title, sections):
        if key != "shift_handover":
            raise StoreNotFound("template not found")
        return {"key": key, "department_key": "production", "title": title, "sections": sections}

    def plant_has_data(self, s, plant_id):
        return self.data.get(s.tenant_id, False)

    def mark_step3(self, s, uid, *, sample=False, note=None, at=None):
        self.recs.setdefault((s.tenant_id, uid), {})["step3_done_at"] = NOW_

    def untagged_stops(self, s, lines, since):
        return len(lines)

    def record_invite(self, s, pid, *, invite_id, reason):
        self.invites.append((pid, reason))

    def queue_email(self, s, email, subject, body):
        self.outbox.append((email, subject))


@pytest.fixture
def fapi(monkeypatch):
    from api.routes import person_onboarding as routes
    from cov267_api import install_session, make_client
    from v3_harness import principal

    orgs = {T_A: _org(), T_B: OrgSnapshot(departments=[], positions=[], admins={U["stranger"]})}
    fake = FakeOb()
    for name in ("sign_in", "refresh_step3", "goals_to_answer", "goals_answered", "templates", "champions", "people_status",
                 "confirm_patch", "see_numbers", "set_skipped", "request_change", "change_requests", "resolve_change_request",
                 "set_champion", "save_template", "plant_has_data", "mark_step3", "untagged_stops", "record_invite", "queue_email"):
        monkeypatch.setattr(routes.ob, name, getattr(fake, name))

    @contextmanager
    def open_(p):
        yield N(user_id=p.user_id, tenant_id=p.tenant_id), orgs[p.tenant_id]

    monkeypatch.setattr(routes, "_open", open_)
    monkeypatch.setattr(routes.store_org, "departments", lambda s: orgs[s.tenant_id].departments)
    monkeypatch.setattr(routes.store_org, "directory", lambda s: {
        "plants": [{"id": PLANT, "name": "Akron"}], "lines": [{"id": LINE_ID, "name": "Filler 1", "plant_id": PLANT}],
        "machines": [], "projects": [], "teams": [], "members": []})

    def one(s, sql, **p):
        if "count(*)" in sql:
            return N(n=0)
        if "from tenant" in sql:
            return N(name="Acme")
        if "department_work" in sql:
            return fake.work[0] if fake.work else None
        if "from plant" in sql:
            return N(id=PLANT)
        return None

    monkeypatch.setattr(routes, "one_or_none", one)
    monkeypatch.setattr(routes, "require_admin", lambda s, what: (_ for _ in ()).throw(
        routes.HTTPException(403, "admins only")) if str(s.user_id) not in (U["boss"], U["stranger"]) else None)
    monkeypatch.setattr(routes.notifications, "get_channels", lambda s: [N(channel="email", enabled=fake.email_on)])
    fake.email_on = False
    from store import kpi_values
    monkeypatch.setattr(kpi_values, "kpis_for", lambda s, u, org=None: [
        N(kpi_key="oee", value=None, status="no_data", feed_hint=""), N(kpi_key="oee", value=71.0, status="ok", feed_hint="x")])
    monkeypatch.setattr(store, "service_session", contextmanager(lambda engine: (yield "svc")))
    monkeypatch.setattr(routes, "get_engine", lambda: object())
    created = []
    monkeypatch.setattr(store.tenants, "create_invite", lambda ss, t, u, email, role: (
        created.append(email) or N(id=uuid.uuid4()), "tok/en"))
    import store.department_work as dw
    monkeypatch.setattr(dw, "create", lambda s, plant, kind, details, by: fake.order.append("create") or fake.work.append(N(x=1)) or N(id=1))
    install_session(monkeypatch)
    client, who = make_client(routes.router)

    def as_(user, tenant=T_A, scopes=None):
        kw = {} if scopes is None else {"scopes": scopes}
        who.current = principal(tenant=tenant, user=U[user], **kw)
        return client

    return N(as_=as_, fake=fake, created=created, routes=routes, who=who)


def test_fake_welcome_flow_for_each_department(fapi):
    lead = ok(fapi.as_("lead").get("/me/onboarding"))
    assert lead["department_key"] == "production" and lead["action"]["sample"] is True and lead["templates"][0]["key"] == "shift_handover"
    assert lead["patch"][0]["label"] == "Filler 1" and lead["numbers"]
    fapi.fake.data[T_A] = True
    real = ok(fapi.as_("lead").get("/me/onboarding"))
    assert real["action"]["sample"] is False and "1 untagged stop today" in real["action"]["detail"]
    ctl = ok(fapi.as_("ctl").get("/me/onboarding"))
    assert ctl["goals"][0]["title"] == "Cut jams" and [s["key"] for s in ctl["steps"]][-1] == "goals"
    assert ctl["action"]["href"] == f"/lines/{LINE_ID}/data-health"
    none = ok(fapi.as_("none").get("/me/onboarding"))
    assert none["action"] is None and none["department_key"] is None


def test_fake_steps_confirm_skip_numbers_and_requests(fapi):
    c = fapi.as_("lead")
    assert ok(c.post("/me/onboarding/confirm"))["steps"][1]["status"] == "done"
    assert ok(c.post("/me/onboarding/skip", json={"step": "numbers"}))["steps"][-1]["status"] == "skipped"
    assert ok(c.post("/me/onboarding/skip", json={"step": "numbers", "skipped": False}))["steps"][-1]["status"] != "skipped"
    assert ok(c.post("/me/onboarding/numbers/seen"))["steps"][-1]["status"] == "done"
    r = ok(c.post("/me/onboarding/change-requests", json={"kind": "line", "note": "wrong"}), 201)
    assert r["in_chart"] is True
    assert ok(fapi.as_("boss").get("/onboarding/change-requests"))[0]["note"] == "wrong"
    assert ok(fapi.as_("lead", scopes=frozenset({"plant:read", "plant:write"})).post(
        f"/onboarding/change-requests/{uuid.uuid4()}", json={"status": "done"}), 204) is None


def test_fake_action_confirm_rules(fapi):
    assert fapi.as_("none").post("/me/onboarding/action/confirm", json={}).status_code == 409        # no department
    assert ok(fapi.as_("lead").post("/me/onboarding/action/confirm", json={}))["action"]["done"] is True   # sample line
    fapi.fake.data[T_A] = True
    assert fapi.as_("ctl").post("/me/onboarding/action/confirm", json={"note": " "}).status_code == 422
    assert ok(fapi.as_("ctl").post("/me/onboarding/action/confirm", json={"note": "Fixed it"}))["action"]["done"] is True
    assert fapi.as_("lead").post("/me/onboarding/action/confirm", json={"note": "x"}).status_code == 409   # shown by records
    assert fapi.as_("npi").post("/me/onboarding/action/confirm", json={}).status_code == 409             # npi starts a launch instead


def test_fake_not_in_chart_and_scopes(fapi):
    assert ok(fapi.as_("ghost").get("/me/onboarding"))["in_chart"] is False
    for url, body in (("/me/onboarding/confirm", None), ("/me/onboarding/numbers/seen", None),
                      ("/me/onboarding/skip", {"step": "patch"}), ("/me/onboarding/action/confirm", {}),
                      ("/me/onboarding/change-requests", {"kind": "line", "note": "x"}),
                      ("/me/onboarding/launch", {"product": "P", "your_name": "N"})):
        r = fapi.as_("ghost").post(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 409, url
    c = fapi.as_("lead", scopes=frozenset({"ingest:write"}))
    assert c.get("/me/onboarding").status_code == 403 and c.get("/onboarding/status").status_code == 403
    c = fapi.as_("lead", scopes=frozenset({"plant:read"}))
    assert c.post("/onboarding/invites", json={}).status_code == 403
    assert c.post("/me/onboarding/launch", json={"product": "P", "your_name": "N"}).status_code == 403
    assert c.put("/onboarding/champions", json={"plant_id": PLANT, "department_key": "npi"}).status_code == 403
    assert c.put(f"/plants/{PLANT}/onboarding-templates/x", json={"title": "T", "sections": [{"title": "S"}]}).status_code == 403
    assert c.post(f"/onboarding/change-requests/{uuid.uuid4()}", json={"status": "done"}).status_code == 403


def test_fake_launch(fapi):
    assert fapi.as_("lead").post("/me/onboarding/launch", json={"product": "P", "your_name": "N"}).status_code == 403
    first = ok(fapi.as_("npi").post("/me/onboarding/launch", json={"product": "Cap", "your_name": "Nia"}), 201)
    assert first["department_key"] == "npi" and len(fapi.fake.work) == 3                  # gate review + two elements
    ok(fapi.as_("npi").post("/me/onboarding/launch", json={"product": "Cap", "your_name": "Nia"}), 201)
    assert len(fapi.fake.work) == 3                                                       # already launched: not again


def test_fake_status_funnel_and_isolation(fapi):
    names = [p["name"] for p in ok(fapi.as_("boss").get("/onboarding/status"))]
    assert names == sorted(names, key=str.lower) and len(names) == 6
    assert ok(fapi.as_("lead").get("/onboarding/status")) == []                                         # only my (empty) subtree
    funnel = {r["department_key"]: r for r in ok(fapi.as_("boss").get("/onboarding/funnel"))}
    assert funnel["production"]["signed_in"] == 2
    assert fapi.as_("lead").get("/onboarding/funnel").status_code == 403
    assert ok(fapi.as_("stranger", T_B).get("/onboarding/status")) == []
    assert ok(fapi.as_("stranger", T_B).get("/onboarding/champions")) == []


def test_fake_invites(fapi):
    batch = ok(fapi.as_("boss").post("/onboarding/invites", json={"department_key": "production"}), 201)
    assert sorted(i["email"] for i in batch["invited"]) == ["champ@z.example", "lead@z.example"]
    assert batch["already_in"] == 0 and batch["no_email"] == 0
    assert batch["emailed"] is False and fapi.fake.outbox == []
    assert fapi.as_("boss").post("/onboarding/invites", json={"channel": "email"}).status_code == 409
    fapi.fake.email_on = True
    emailed = ok(fapi.as_("boss").post("/onboarding/invites", json={"channel": "email", "department_key": "controls"}), 201)
    assert emailed["emailed"] is True and [e[0] for e in fapi.fake.outbox] == ["ctl@z.example"] and "invited you" in fapi.fake.outbox[0][1]
    assert ok(fapi.as_("boss").post("/onboarding/invites", json={"department_key": "plant_leadership"}), 201)["already_in"] == 1
    assert ok(fapi.as_("boss").post("/onboarding/invites", json={"plant_id": str(uuid.uuid4())}), 201)["invited"] == []
    assert fapi.as_("lead").post("/onboarding/invites", json={}).status_code == 403
    assert ok(fapi.as_("stranger", T_B).post("/onboarding/invites", json={}), 201)["invited"] == []


def test_fake_invite_cap_and_champion_first(fapi, monkeypatch):
    monkeypatch.setattr(fapi.routes, "MAX_INVITES", 1)
    assert fapi.as_("boss").post("/onboarding/invites", json={}).status_code == 422
    monkeypatch.setattr(fapi.routes, "MAX_INVITES", 500)
    ok(fapi.as_("boss").put("/onboarding/champions", json={"plant_id": PLANT, "department_key": "production", "person_id": U["champ"]}))
    batch = ok(fapi.as_("boss").post("/onboarding/invites", json={"department_key": "production"}), 201)
    assert batch["invited"][0]["champion"] is True


def test_fake_champion_panel_templates_and_errors(fapi):
    ok(fapi.as_("boss").put("/onboarding/champions", json={"plant_id": PLANT, "department_key": "production", "person_id": U["lead"]}))
    panel = ok(fapi.as_("lead").get("/me/onboarding"))["champion"]
    assert panel[0]["department_key"] == "production" and len(panel[0]["people"]) >= 1
    assert ok(fapi.as_("boss").put("/onboarding/champions", json={"plant_id": PLANT, "department_key": "production"})) == []
    url = f"/plants/{PLANT}/onboarding-templates"
    assert len(ok(fapi.as_("boss").get(url))) == 2
    body = {"title": "Akron handover", "sections": [{"title": "Line", "items": ["Open stops"]}]}
    assert ok(fapi.as_("boss").put(f"{url}/shift_handover", json=body))["title"] == "Akron handover"
    assert fapi.as_("boss").put(f"{url}/nope", json=body).status_code == 404
    assert fapi.as_("boss").put(f"{url}/shift_handover", json={"title": "T", "sections": []}).status_code == 422
    assert fapi.as_("boss").put(f"{url}/shift_handover", json={"title": "", "sections": body["sections"]}).status_code == 422
    assert fapi.as_("boss").post("/onboarding/change-requests/not-a-uuid", json={"status": "done"}).status_code == 422
    assert fapi.as_("boss").post(f"/onboarding/change-requests/{uuid.UUID(int=0)}", json={"status": "done"}).status_code == 404


def test_bug_launch_signs_in_before_making_work(fapi):
    """Step 3 counts records made since sign-in: a launch as the very first thing must sign the person in first."""
    ok(fapi.as_("npi").post("/me/onboarding/launch", json={"product": "Cap", "your_name": "Nia"}), 201)
    order = fapi.fake.order
    assert order.index("sign_in") < order.index("create")
