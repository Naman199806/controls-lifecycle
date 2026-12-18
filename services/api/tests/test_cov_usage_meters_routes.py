"""Coverage for api.routes.usage_meters over an in-memory store.usage_meters (tenant-keyed)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
from store.errors import StoreInvalidTransition, StoreNotFound

from api.routes import usage_meters as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, principal

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
TODAY = NOW.date()
PLANT, LINE = uuid4(), uuid4()
MACHINE = uuid4()
MACHINE_OWNER = {MACHINE: TENANT_A}


class FakeUM:
    KINDS = ("run_hours", "cycles", "parts")

    def __init__(self):
        self.plans = {}
        self.meters_ = {}
        self.usage_ = {}
        self.manual = {}
        self.warn = {}
        self.signal_kinds = set()
        self.tickets = []

    def machine(self, s, machine_id):
        if MACHINE_OWNER.get(machine_id) != s.tenant_id:
            raise StoreNotFound("machine not found")
        return N(id=machine_id, name="Filler", line_id=LINE, plant_id=PLANT)

    def signals(self, s, machine_id):
        return [N(kind=k) for k in self.signal_kinds]

    def has_signal(self, sigs, kind):
        return any(x.kind == kind for x in sigs)

    def ensure_meter(self, s, machine_id, kind, per_cycle=None):
        key = (s.tenant_id, machine_id, kind)
        if key not in self.meters_:
            self.meters_[key] = N(id=uuid4(), machine_id=machine_id, kind=kind, per_cycle=per_cycle or 1, computed_to=None,
                                  check_reason=None)
        return self.meters_[key]

    def meters(self, s, machine_ids):
        return [m for (t, mid, k), m in self.meters_.items() if t == s.tenant_id and mid in machine_ids]

    def usage(self, s, ids, since):
        return {i: dict(self.usage_.get(i, {})) for i in ids}

    def meter_spans(self, s, ids):
        return {i: (TODAY - timedelta(days=20), sum(self.usage_.get(i, {}).values())) for i in ids if i in self.usage_}

    def warn_pct(self, s, plant_id):
        return self.warn.get((s.tenant_id, plant_id), 90)

    def set_warn_pct(self, s, plant_id, pct):
        self.warn[(s.tenant_id, plant_id)] = pct
        return pct

    def create_plan(self, s, machine_id, *, title, every, last_done, offsets, by):
        p = N(id=uuid4(), machine_id=machine_id, machine_name="Filler", line_id=LINE, plant_id=PLANT, title=title,
              every_run_hours=every.get("run_hours"), every_cycles=every.get("cycles"), every_parts=every.get("parts"),
              every_days=every.get("days"), base_on=last_done, base_run_hours=offsets.get("run_hours", 0.0),
              base_cycles=offsets.get("cycles", 0.0), base_parts=offsets.get("parts", 0.0), status="active", ticket_id=None,
              ticket_number=None, ticket_status=None, tenant=s.tenant_id, by=by)
        self.plans[p.id] = p
        return p

    def get_plan(self, s, plan_id):
        p = self.plans.get(plan_id)
        if p is None or p.tenant != s.tenant_id:
            raise StoreNotFound("usage plan not found")
        return p

    def list_plans(self, s, *, plant_id=None, machine_id=None, cursor=None, limit=None):
        items = [p for p in self.plans.values() if p.tenant == s.tenant_id and p.status == "active"
                 and (machine_id is None or p.machine_id == machine_id) and (plant_id is None or p.plant_id == plant_id)]
        return store.Page(items=items, next_cursor=None)

    def retire_plan(self, s, plan_id):
        p = self.get_plan(s, plan_id)
        p.status = "retired"
        return p

    def open_ticket(self, s, plan_id, *, by, why):
        p = self.get_plan(s, plan_id)
        if p.status != "active":
            raise StoreInvalidTransition("this plan is retired")
        p.ticket_id, p.ticket_number, p.ticket_status = uuid4(), 7, "open"
        self.tickets.append(why)

    def services(self, s, plan_id, limit):
        return [N(ticket_id=uuid4(), done_on=TODAY, outcome="done", used={"run_hours": 500.0}, meters={"run_hours": 500.0},
                  by_name="Ana", at=NOW)]

    def last_manual(self, s, meter_id):
        return self.manual.get(meter_id, [None])[-1] if meter_id in self.manual else None

    def add_manual(self, s, meter_id, day, reading, spread, by):
        self.manual.setdefault(meter_id, []).append((day, reading))
        self.usage_.setdefault(meter_id, {}).update(spread)

    def manual_readings(self, s, meter_id):
        return [N(day=d, reading=r, by_name=None, recorded_at=NOW) for d, r in self.manual.get(meter_id, [])]


@pytest.fixture
def env(monkeypatch):
    fake = FakeUM()
    monkeypatch.setattr(routes, "_store", lambda: fake)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    install_session(monkeypatch)
    c, who = make_client(routes.router)
    return c, who, fake


PLAN = {"title": "Grease the chain", "every_run_hours": 100, "every_cycles": 1000, "every_days": 30, "your_name": "Ana",
        "parts_per_cycle": 2}


def test_default_clock_and_store():
    assert datetime.now(timezone.utc) - __import__("api.routes.usage_meters", fromlist=["x"])._now() < timedelta(seconds=5)
    assert routes._store().KINDS == ("run_hours", "cycles", "parts")


def test_create_list_ticket_history_retire(env):
    c, _, fake = env
    r = c.post(f"/machines/{MACHINE}/usage-plans", json={**PLAN, "last_done": str(TODAY)})
    assert r.status_code == 201, r.text
    b = r.json()
    assert {x["kind"] for x in b["criteria"]} == {"run_hours", "cycles", "days"} and b["state"] == "ok"
    pid = b["id"]
    assert [p["id"] for p in c.get("/usage-plans").json()["items"]] == [pid]
    assert [p["id"] for p in c.get("/usage-plans", params={"plant_id": str(PLANT), "machine_id": str(MACHINE)}).json()["items"]] == [pid]
    t = c.post(f"/usage-plans/{pid}/ticket", json={"your_name": " Ana "})
    assert t.status_code == 200 and t.json()["ticket_number"] == 7 and fake.tickets[0].startswith("PM for usage plan")
    assert c.get(f"/usage-plans/{pid}/history").json()[0]["outcome"] == "done"
    ret = c.post(f"/usage-plans/{pid}/retire")
    assert ret.status_code == 200
    assert c.get("/usage-plans").json()["items"] == []
    assert c.post(f"/usage-plans/{pid}/ticket", json={"your_name": "Ana"}).status_code == 409   # retired plan


def test_empty_list_and_old_last_done_and_due_plan(env):
    c, _, fake = env
    assert c.get("/usage-plans").json() == {"items": [], "next_cursor": None}
    old = str(TODAY - timedelta(days=60))
    b = c.post(f"/machines/{MACHINE}/usage-plans", json={"title": "Calendar", "every_days": 30, "last_done": old,
                                                          "your_name": "Ana"}).json()
    assert b["state"] == "due" and b["suggest_ticket"] is False and b["ticket_id"] is None   # calendar due -> auto, not suggested
    future = str(TODAY + timedelta(days=5))
    assert c.post(f"/machines/{MACHINE}/usage-plans", json={"title": "Future", "every_days": 30, "last_done": future,
                                                             "your_name": "Ana"}).status_code == 201     # clamped to today


def test_due_on_flagged_meter_only_suggests_a_ticket(env):
    c, _, fake = env
    b = c.post(f"/machines/{MACHINE}/usage-plans", json={"title": "Hours", "every_run_hours": 10, "last_done": str(TODAY - timedelta(days=3)),
                                                          "your_name": "Ana"}).json()
    meter = fake.ensure_meter(N(tenant_id=TENANT_A), MACHINE, "run_hours")
    meter.check_reason = "Counter jumped"
    fake.usage_[meter.id] = {TODAY - timedelta(days=1): 40.0}
    got = c.get("/usage-plans").json()["items"][0]
    assert got["state"] == "due" and got["suggest_ticket"] is True and got["check_this"] == ["run hours: Counter jumped"]


def test_plan_errors_422_404_403(env):
    c, who, _ = env
    assert c.post(f"/machines/{MACHINE}/usage-plans", json={**PLAN, "every_days": 0}).status_code == 422
    assert c.post(f"/machines/{MACHINE}/usage-plans", json={**PLAN, "your_name": ""}).status_code == 422
    assert c.post(f"/machines/{uuid4()}/usage-plans", json=PLAN).status_code == 404
    assert c.post(f"/usage-plans/{uuid4()}/retire").status_code == 404
    assert c.post(f"/usage-plans/{uuid4()}/ticket", json={"your_name": "A"}).status_code == 404
    assert c.get(f"/usage-plans/{uuid4()}/history").status_code == 404
    assert c.get("/usage-plans", params={"limit": 201}).status_code == 422
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post(f"/machines/{MACHINE}/usage-plans", json=PLAN).status_code == 403
    assert c.post(f"/usage-plans/{uuid4()}/retire").status_code == 403
    assert c.post(f"/usage-plans/{uuid4()}/ticket", json={"your_name": "A"}).status_code == 403
    assert c.put(f"/plants/{PLANT}/usage-settings", json={"warn_pct": 80}).status_code == 403
    assert c.post(f"/machines/{MACHINE}/usage-meters/run_hours/readings",
                  json={"reading": 1, "your_name": "A"}).status_code == 403
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get("/usage-plans").status_code == 403
    assert c.get(f"/machines/{MACHINE}/usage-meters").status_code == 403
    assert c.get(f"/plants/{PLANT}/usage-settings").status_code == 403


def test_other_tenant_cannot_see_or_change_plans(env):
    c, who, _ = env
    pid = c.post(f"/machines/{MACHINE}/usage-plans", json=PLAN).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/usage-plans").json()["items"] == []
    assert c.post(f"/usage-plans/{pid}/retire").status_code == 404
    assert c.get(f"/usage-plans/{pid}/history").status_code == 404
    assert c.get(f"/machines/{MACHINE}/usage-meters").status_code == 404
    assert c.post(f"/machines/{MACHINE}/usage-plans", json=PLAN).status_code == 404


def test_meters_and_hand_readings(env):
    c, _, fake = env
    m = c.get(f"/machines/{MACHINE}/usage-meters").json()
    assert [x["kind"] for x in m["meters"]] == ["run_hours", "cycles", "parts"] and m["meters"][0]["source"] == "manual"
    assert m["meters"][0]["per_day"] is None and m["meters"][0]["readings"] == []
    r = c.post(f"/machines/{MACHINE}/usage-meters/run_hours/readings",
               json={"reading": 100, "day": str(TODAY - timedelta(days=10)), "your_name": "Ana"})
    assert r.status_code == 200, r.text
    r = c.post(f"/machines/{MACHINE}/usage-meters/run_hours/readings", json={"reading": 150, "your_name": "Ana"})
    assert r.status_code == 200
    rh = r.json()["meters"][0]
    assert rh["readings"][0]["by_name"] == "" and rh["total"] > 0 and rh["per_day"] is not None


def test_reading_errors(env):
    c, _, fake = env
    url = f"/machines/{MACHINE}/usage-meters/run_hours/readings"
    assert c.post(url, json={"reading": 1, "day": str(TODAY + timedelta(days=1)), "your_name": "A"}).status_code == 422
    assert c.post(url, json={"reading": -1, "your_name": "A"}).status_code == 422
    assert c.post(f"/machines/{MACHINE}/usage-meters/weeks/readings", json={"reading": 1, "your_name": "A"}).status_code == 422
    first = str(TODAY - timedelta(days=5))
    c.post(url, json={"reading": 100, "day": first, "your_name": "A"})
    assert c.post(url, json={"reading": 50, "your_name": "A"}).status_code == 422          # went backwards, not a reset
    assert c.post(url, json={"reading": 100, "day": first, "your_name": "A"}).status_code == 422   # not a later day
    assert c.post(url, json={"reading": 5, "reset": True, "your_name": "A"}).status_code == 200
    fake.signal_kinds = {"run_hours"}
    assert c.post(url, json={"reading": 500, "your_name": "A"}).status_code == 409
    assert c.get(f"/machines/{MACHINE}/usage-meters").json()["meters"][0]["source"] == "signal"
    assert c.post(f"/machines/{uuid4()}/usage-meters/parts/readings", json={"reading": 1, "your_name": "A"}).status_code == 404


def test_usage_settings(env):
    c, who, _ = env
    assert c.get(f"/plants/{PLANT}/usage-settings").json() == {"warn_pct": 90}
    assert c.put(f"/plants/{PLANT}/usage-settings", json={"warn_pct": 75}).json() == {"warn_pct": 75}
    assert c.get(f"/plants/{PLANT}/usage-settings").json() == {"warn_pct": 75}
    assert c.put(f"/plants/{PLANT}/usage-settings", json={"warn_pct": 0}).status_code == 422
    assert c.put(f"/plants/{PLANT}/usage-settings", json={"warn_pct": 101}).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/plants/{PLANT}/usage-settings").json() == {"warn_pct": 90}
