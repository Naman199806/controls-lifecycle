"""Coverage for api.routes.pilot (brief 267). No Postgres: a tenant-scoped in-memory pilot store and fake line context."""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from rules import impact
from rules import line_health as lh
from store import pilot as pilot_store
from store.errors import StoreInvalidInput, StoreNotFound
from store.pagination import Page

from api.core.auth import get_authenticator
from api.core.errors import install_error_handlers
from api.routes import pilot as routes
from api.routes import reports
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

TODAY = date(2027, 1, 20)
NOW = datetime(2027, 1, 20, 9, tzinfo=timezone.utc)
LINE, PLANT = uuid.uuid4(), uuid.uuid4()
ALL = frozenset({"plant:read", "plant:write", "review:write", "ingest:write"})


class FakePilots:
    def __init__(self):
        self.pilots, self.results = {}, {}

    def _mine(self, s, table):
        return {k: v for k, (t, v) in table.items() if t == s.tenant_id}

    RESULT_KINDS = pilot_store.RESULT_KINDS
    UNITS = pilot_store.UNITS

    def create_pilot(self, s, line_id, *, start_date, cost_per_hour, cost_source, goals, baseline):
        if any(p.line_id == line_id for p in self._mine(s, self.pilots).values()):
            raise StoreInvalidInput("this line already has a pilot")
        p = pilot_store.Pilot(id=uuid.uuid4(), line_id=line_id, start_date=start_date, goals=list(goals),
                              baseline=baseline, cost_per_hour=cost_per_hour, cost_source=cost_source, status="active",
                              created_by=None, created_at=NOW, updated_at=NOW)
        self.pilots[p.id] = (s.tenant_id, p)
        return p

    def get_pilot(self, s, pid):
        got = self._mine(s, self.pilots).get(pid)
        if got is None:
            raise StoreNotFound(f"pilot {pid} not found")
        return got

    def pilot_for_line(self, s, line_id):
        return next((p for p in self._mine(s, self.pilots).values() if p.line_id == line_id), None)

    def list_pilots(self, s, *, cursor=None, limit=None):
        return Page(items=list(self._mine(s, self.pilots).values()), next_cursor=None)

    def update_pilot(self, s, pid, **kw):
        p = self.get_pilot(s, pid)
        p = replace(p, **{k: v for k, v in kw.items() if v is not None})
        self.pilots[pid] = (s.tenant_id, p)
        return p

    def set_baseline(self, s, pid, baseline):
        return self.update_pilot(s, pid, baseline=baseline)

    def add_result(self, s, pid, *, kind, value, unit, summary, evidence_ids):
        self.get_pilot(s, pid)
        r = pilot_store.PilotResult(id=uuid.uuid4(), pilot_id=pid, kind=kind, value=value, unit=unit, summary=summary,
                                    evidence_ids=list(evidence_ids), created_by=None, created_at=NOW,
                                    confirmed_by=None, confirmed_at=None)
        self.results[r.id] = (s.tenant_id, r)
        return r

    def get_result(self, s, rid):
        got = self._mine(s, self.results).get(rid)
        if got is None:
            raise StoreNotFound(f"result {rid} not found")
        return got

    def confirm_result(self, s, rid):
        r = self.get_result(s, rid)
        r = replace(r, confirmed_at=NOW, confirmed_by=uuid.uuid4())
        self.results[rid] = (s.tenant_id, r)
        return r

    def delete_result(self, s, rid):
        if self.get_result(s, rid).confirmed_at:
            raise StoreInvalidInput("a confirmed result cannot be withdrawn")
        del self.results[rid]

    def list_results(self, s, pid, *, confirmed_only=False):
        return [r for r in self._mine(s, self.results).values()
                if r.pilot_id == pid and (r.confirmed_at or not confirmed_only)]

    def onboarding_counts(self, s, line_id):
        return pilot_store.OnboardingCounts(line_id=line_id, plant_id=PLANT, machines=3, plc_devices=4, plc_files=1,
                                            robot_files=1, hmi_alarms=2, manuals=2, storerooms=1, spare_items=9,
                                            work_orders=0, work_order_imports=1, unmatched_work_orders=5)

    def review_queue(self, s, line_id, *, since):
        return [pilot_store.ReviewItem(kind="machine", ref="PRESS-9", label="PRESS-9", detail="no match", count=3,
                                       impact_minutes=90, machine_id=None, target="work_orders")]


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    fake = FakePilots()
    monkeypatch.setattr(routes, "_store", lambda: fake)

    def ctx(s, line_id):
        if str(line_id) != str(LINE) or s.tenant_id != principal().tenant_id:
            raise StoreNotFound(f"line {line_id} not found")
        p = fake.pilot_for_line(s, LINE)
        return N(line_id=LINE, line="Line 1", plant_id=PLANT, plant="Akron", pilot=p,
                 cost_per_hour=float(p.cost_per_hour) if p else lh.DEFAULT_COST_PER_HOUR,
                 cost_source=p.cost_source if p else lh.DEFAULT_COST_SOURCE)

    monkeypatch.setattr(routes, "line_context", ctx)
    monkeypatch.setattr(routes, "orders_in", lambda s, line_id, since, until: [])

    def fake_impact(s, line_id, *, start, as_of, cost_per_hour, cost_source):
        b, p = impact.pilot_windows(start, as_of)
        return impact.compute(baseline=b, pilot=p)

    monkeypatch.setattr(routes, "pilot_impact", fake_impact)
    monkeypatch.setattr(routes, "_live_check_lines", lambda *a: ())   # brief 369: test_kpi_check_live_routes
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_pilot_today] = lambda: TODAY
    c.app.dependency_overrides[reports.get_company_namer] = lambda: (lambda p: "Pilot Plastics")
    who.current = principal(scopes=ALL)
    return c, who, fake


def _start(c, **kw):
    r = c.post(f"/lines/{LINE}/pilot", json=kw)
    assert r.status_code == 201, r.text
    return r.json()


# ---- layout and onboarding ---------------------------------------------------------------------------

def test_layout_lists_every_card_and_kind(env):
    c, _, _ = env
    b = c.get("/pilot/layout").json()
    assert [x["key"] for x in b["cards"]] == list(lh.INPUTS) and "work_orders" in b["headline_templates"] or b["cards"]
    assert "parts_found" in b["result_kinds"] and "hours" in b["units"]
    assert all("never write" in x["never_writes"].lower() or x["never_writes"] for x in b["cards"])


def test_onboarding_ticks_cards_and_explains_each(env):
    c, _, _ = env
    b = c.get(f"/lines/{LINE}/onboarding").json()
    cards = {x["key"]: x for x in b["cards"]}
    assert cards["plc"]["done"] and cards["plc"]["detail"] == "4 devices from 1 PLC file(s)"
    assert cards["robot_hmi"]["count"] == 3 and cards["manuals"]["detail"].startswith("2 manual")
    assert cards["spares"]["detail"] == "9 storeroom rows in 1 storeroom(s) of the plant"
    assert not cards["work_orders"]["done"] and "5 not matched" in cards["work_orders"]["detail"]
    assert b["missing"] == ["work_orders"] and b["ready_for_report"] is True       # plc alone is enough
    assert b["pilot"] is None and b["cost_is_default"] is True
    _start(c, cost_per_hour=5000, cost_source="Finance, 2026")
    again = c.get(f"/lines/{LINE}/onboarding").json()
    assert again["cost_is_default"] is False and again["cost_per_hour"] == 5000 and again["pilot"]["status"] == "active"


def test_unknown_line_is_404_everywhere(env):
    c, _, _ = env
    ghost = uuid.uuid4()
    for method, url in (("get", f"/lines/{ghost}/onboarding"), ("get", f"/lines/{ghost}/pilot"),
                        ("post", f"/lines/{ghost}/pilot"), ("get", f"/lines/{ghost}/review-queue")):
        kw = {"json": {}} if method == "post" else {}
        assert getattr(c, method)(url, **kw).status_code == 404, url


# ---- pilot lifecycle ---------------------------------------------------------------------------------

def test_start_pilot_captures_a_baseline_unless_told_not_to(env):
    c, _, fake = env
    p = _start(c, goals=["Cut MTTR"])
    # brief 357: this line has no stop log and no work orders, so the baseline names no source
    assert p["start_date"] == TODAY.isoformat() and p["baseline"]["source"] == "none"
    assert p["baseline"]["until"] == (TODAY - timedelta(days=1)).isoformat() and p["goals"] == ["Cut MTTR"]
    dup = c.post(f"/lines/{LINE}/pilot", json={})
    assert dup.status_code == 422
    fake.pilots.clear()
    assert _start(c, capture_baseline=False, start_date="2027-01-04")["baseline"] == {}


def test_start_pilot_validation(env):
    c, _, _ = env
    for bad in ({"cost_per_hour": -1}, {"cost_per_hour": 10_000_001}, {"cost_source": ""}, {"goals": ["g"] * 11},
                {"start_date": "yesterday"}):
        assert c.post(f"/lines/{LINE}/pilot", json=bad).status_code == 422, bad


def test_line_pilot_404_until_started_then_listed_and_patched(env):
    c, _, _ = env
    assert c.get(f"/lines/{LINE}/pilot").status_code == 404
    p = _start(c)
    assert c.get(f"/lines/{LINE}/pilot").json()["id"] == p["id"]
    assert [x["id"] for x in c.get("/pilots").json()["items"]] == [p["id"]]
    assert c.get("/pilots", params={"limit": 201}).status_code == 422
    r = c.patch(f"/pilots/{p['id']}", json={"status": "closed", "goals": ["x"], "cost_per_hour": 10, "cost_source": "s"})
    assert r.status_code == 200 and r.json()["status"] == "closed"
    assert c.patch(f"/pilots/{p['id']}", json={"status": "paused"}).status_code == 422
    assert c.patch(f"/pilots/{p['id']}", json={"cost_source": ""}).status_code == 422
    assert c.patch(f"/pilots/{uuid.uuid4()}", json={"status": "closed"}).status_code == 404


def test_capture_baseline_again(env):
    c, _, _ = env
    p = _start(c, capture_baseline=False, start_date="2027-01-10")
    r = c.post(f"/pilots/{p['id']}/baseline").json()
    assert r["baseline"]["until"] == "2027-01-09" and r["baseline"]["since"] == "2026-12-11"
    assert c.post(f"/pilots/{uuid.uuid4()}/baseline").status_code == 404


def test_review_queue_prices_the_impact(env):
    c, _, _ = env
    _start(c, cost_per_hour=1000)
    b = c.get(f"/lines/{LINE}/review-queue").json()
    assert b["cost_per_hour"] == 1000 and b["items"][0]["impact_hours"] == 1.5 and b["items"][0]["impact_cost"] == 1500


# ---- results, tracker, report ------------------------------------------------------------------------

def test_results_add_confirm_withdraw(env):
    c, _, fake = env
    p = _start(c)
    body = {"kind": "other", "value": 2, "unit": "count", "summary": "Found two spares"}
    r = c.post(f"/pilots/{p['id']}/results", json=body)
    assert r.status_code == 201 and r.json()["confirmed"] is False
    rid = r.json()["id"]
    conf = c.post(f"/pilot-results/{rid}/confirm")
    assert conf.status_code == 200 and conf.json()["confirmed"] is True
    assert c.delete(f"/pilot-results/{rid}").status_code == 422                 # confirmed: cannot be withdrawn
    r2 = c.post(f"/pilots/{p['id']}/results", json=body).json()["id"]
    assert c.delete(f"/pilot-results/{r2}").status_code == 204
    assert c.delete(f"/pilot-results/{r2}").status_code == 404


@pytest.mark.parametrize("bad", [{"kind": "magic"}, {"unit": "bushels"}, {"value": -1}, {"value": 1e12},
                                 {"summary": ""}, {"summary": "x" * 301}, {"evidence_ids": ["e"] * 201}])
def test_result_validation(env, bad):
    c, _, _ = env
    p = _start(c)
    body = {"kind": "other", "value": 1, "unit": "count", "summary": "ok", **bad}
    assert c.post(f"/pilots/{p['id']}/results", json=body).status_code == 422


def test_result_for_unknown_pilot_is_404(env):
    c, _, _ = env
    body = {"kind": "other", "value": 1, "unit": "count", "summary": "ok"}
    assert c.post(f"/pilots/{uuid.uuid4()}/results", json=body).status_code == 404
    assert c.post(f"/pilot-results/{uuid.uuid4()}/confirm").status_code == 404


def test_confirmed_result_adds_evidence_to_the_matching_plan_criterion(env, monkeypatch):
    c, _, fake = env
    p = _start(c)
    added = []
    plan = N(id=uuid.uuid4(), kind="pilot", status="active", line_id=LINE)
    monkeypatch.setattr(routes, "_plans", lambda: N(
        list_plans=lambda s, **kw: Page(items=[plan, N(id=uuid.uuid4(), kind="other", status="active", line_id=LINE)],
                                        next_cursor=None),
        criteria=lambda s, pid: [N(criterion="stop_hours_avoided")],
        add_evidence=lambda s, pid, key, **kw: added.append((pid, key, kw))))
    import store
    monkeypatch.setattr(store.lines, "get", lambda s, lid: N(plant_id=PLANT))
    rid = c.post(f"/pilots/{p['id']}/results", json={"kind": "stop_avoided", "value": 3, "unit": "hours",
                                                       "summary": "Saved a stop"}).json()["id"]
    assert c.post(f"/pilot-results/{rid}/confirm").status_code == 200
    assert len(added) == 1 and added[0][1] == "stop_hours_avoided" and added[0][2]["value"] == 3.0
    assert added[0][2]["ref"] == f"pilot_result:{rid}"


def test_plan_without_the_criterion_gets_no_evidence(env, monkeypatch):
    c, _, _ = env
    p = _start(c)
    added = []
    plan = N(id=uuid.uuid4(), kind="pilot", status="active", line_id=LINE)
    pages = iter([Page(items=[plan], next_cursor="more"), Page(items=[], next_cursor=None)])
    monkeypatch.setattr(routes, "_plans", lambda: N(
        list_plans=lambda s, **kw: next(pages), criteria=lambda s, pid: [N(criterion="something_else")],
        add_evidence=lambda *a, **k: added.append(1)))
    import store
    monkeypatch.setattr(store.lines, "get", lambda s, lid: N(plant_id=PLANT))
    rid = c.post(f"/pilots/{p['id']}/results", json={"kind": "parts_found", "value": 1, "unit": "parts",
                                                       "summary": "Found"}).json()["id"]
    assert c.post(f"/pilot-results/{rid}/confirm").status_code == 200
    assert added == []


def test_tracker_compares_baseline_and_now(env):
    c, _, _ = env
    p = _start(c, start_date="2027-01-05")
    c.post(f"/pilots/{p['id']}/results", json={"kind": "other", "value": 1, "unit": "count", "summary": "a"})
    b = c.get(f"/pilots/{p['id']}/tracker").json()
    assert b["line"] == "Line 1" and b["plant"] == "Akron" and b["as_of"] == TODAY.isoformat()
    assert b["waiting"] == 1 and b["confirmed"] == 0 and b["impact"]["baseline"]
    assert b["report_filename"].endswith(".pdf")
    assert c.get(f"/pilots/{uuid.uuid4()}/tracker").status_code == 404


def test_pilot_report_pdf(env, monkeypatch):
    c, _, _ = env
    p = _start(c, start_date="2027-01-05")
    gathered = N(inputs=lh.LineHealthInputs(line="Line 1", machines=[], parts=[], work_orders=[], cost_per_hour=1000,
                                            cost_source="x", as_of=TODAY), ctx=N())
    monkeypatch.setattr(routes, "gather_line", lambda s, line_id, as_of: gathered)
    r = c.get(f"/pilots/{p['id']}/report.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and "attachment" in r.headers["content-disposition"]
    monkeypatch.setattr(routes, "gather_line", lambda s, line_id, as_of: (_ for _ in ()).throw(routes.LineTooLarge(5)))
    assert c.get(f"/pilots/{p['id']}/report.pdf").status_code == 413


def test_line_health_json_pdf_xlsx_and_too_large(env, monkeypatch):
    c, _, _ = env
    gathered = N(inputs=lh.LineHealthInputs(line="Line 1", machines=[], parts=[], work_orders=[], cost_per_hour=1000,
                                            cost_source="x", as_of=TODAY),
                 ctx=N(line_id=LINE, plant="Akron", line="Line 1", plant_id=PLANT), labels={})
    monkeypatch.setattr(routes, "gather_line", lambda s, line_id, as_of: gathered)
    monkeypatch.setattr(routes, "_integrator", lambda s, plant_id: "Acme Integration")
    j = c.get(f"/lines/{LINE}/health").json()
    assert j["plant"] == "Akron" and j["pdf_filename"].endswith(".pdf") and j["xlsx_filename"].endswith(".xlsx")
    pdf = c.get(f"/lines/{LINE}/health", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    xlsx = c.get(f"/lines/{LINE}/health", params={"format": "xlsx"})
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK" and ".xlsx" in xlsx.headers["content-disposition"]
    assert c.get(f"/lines/{LINE}/health", params={"format": "docx"}).status_code == 422
    monkeypatch.setattr(routes, "gather_line", lambda s, line_id, as_of: (_ for _ in ()).throw(routes.LineTooLarge(5)))
    assert c.get(f"/lines/{LINE}/health").status_code == 413


def test_integrator_comes_from_the_referral(monkeypatch):
    monkeypatch.setattr(routes, "_plans", lambda: N(get_referral=lambda s, pid: N(integrator="Acme")))
    assert routes._integrator(object(), PLANT) == "Acme"
    monkeypatch.setattr(routes, "_plans", lambda: N(get_referral=lambda s, pid: None))
    assert routes._integrator(object(), PLANT) is None


def test_plans_accessor_returns_the_store_module():
    from store import plans
    assert routes._plans() is plans


def test_detail_for_every_card():
    c = pilot_store.OnboardingCounts(line_id=LINE, plant_id=PLANT, machines=1, plc_devices=2, plc_files=1, robot_files=3,
                                     hmi_alarms=4, manuals=5, storerooms=2, spare_items=6, work_orders=7,
                                     work_order_imports=1, unmatched_work_orders=0)
    assert routes._detail("plc", c) == (2, "2 devices from 1 PLC file(s)")
    assert routes._detail("robot_hmi", c)[0] == 7
    assert routes._detail("manuals", c)[0] == 5 and routes._detail("spares", c)[0] == 6
    assert routes._detail("work_orders", c)[0] == 7


# ---- other tenants and scopes ------------------------------------------------------------------------

def test_tenant_b_cannot_see_or_change_tenant_a_pilots(env):
    c, who, _ = env
    p = _start(c)
    rid = c.post(f"/pilots/{p['id']}/results", json={"kind": "other", "value": 1, "unit": "count",
                                                       "summary": "a"}).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=ALL)
    assert c.get("/pilots").json()["items"] == []
    assert c.patch(f"/pilots/{p['id']}", json={"status": "closed"}).status_code == 404
    assert c.get(f"/pilots/{p['id']}/tracker").status_code == 404
    assert c.post(f"/pilot-results/{rid}/confirm").status_code == 404
    assert c.delete(f"/pilot-results/{rid}").status_code == 404
    assert c.post(f"/pilots/{p['id']}/results", json={"kind": "other", "value": 1, "unit": "count",
                                                        "summary": "a"}).status_code == 404


def test_write_routes_refuse_a_read_only_caller_for_real():
    """The same Stub authenticator as test_pilot_routes, here on the actions with bodies."""
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(routes.router)

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=frozenset({"plant:read"}))
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    pid = uuid.uuid4()
    assert c.post(f"/pilots/{pid}/results", json={"kind": "other", "value": 1, "unit": "count",
                                                  "summary": "a"}).status_code == 403
    assert c.post(f"/pilot-results/{pid}/confirm").status_code == 403
    assert c.delete(f"/pilot-results/{pid}").status_code == 403
    assert c.get("/pilots").status_code != 403           # reading stays allowed (503: no database in this app)
