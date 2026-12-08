"""Pilot tracker <-> pilot plan (briefs 107 and 115) on in-memory stores. No network, no LLM.

- A result a person confirms on the tracker posts evidence to the matching success criterion of the line's
  active pilot plan (parts found -> discontinued parts with no spare; stop avoided -> hours of stop avoided).
- A plant referred by a system integrator gets a co-branded line health report.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from uuid import UUID, uuid4

import pytest
import store
from openpyxl import load_workbook
from plans_fake import FakePlans
from store.errors import StoreInvalidTransition

from api.routes import pilot as routes
from test_line_health_report import LABELS, health
from api.reports.line_health import render_health_pdf, render_health_xlsx

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, install_fake_store, make_client, principal

NOW = datetime(2027, 1, 10, tzinfo=timezone.utc)


@dataclass(frozen=True)
class _Pilot:
    id: UUID
    line_id: UUID


@dataclass(frozen=True)
class _Result:
    id: UUID
    pilot_id: UUID
    kind: str
    value: float
    unit: str
    summary: str
    evidence_ids: list
    created_at: datetime
    confirmed_by: UUID | None = None
    confirmed_at: datetime | None = None

    @property
    def confirmed(self) -> bool:
        return self.confirmed_at is not None


class FakePilotStore:
    """Just the pilot calls the confirm route makes."""

    RESULT_KINDS = ("parts_found", "stop_avoided", "downtime_reduced", "repeat_fault_fixed", "knowledge_added", "other")
    UNITS = ("parts", "hours", "faults", "machines", "usd", "count")

    def __init__(self):
        self.pilots: dict[UUID, _Pilot] = {}
        self.results: dict[UUID, _Result] = {}

    def add(self, pilot, kind, value, unit, summary, confirmed=False):
        r = _Result(id=uuid4(), pilot_id=pilot.id, kind=kind, value=value, unit=unit, summary=summary,
                    evidence_ids=[], created_at=NOW, confirmed_by=UUID(USER_A) if confirmed else None,
                    confirmed_at=NOW if confirmed else None)
        self.results[r.id] = r
        return r

    def add_result(self, s, pid, *, kind, value, unit, summary, evidence_ids):
        return self.add(self.get_pilot(s, pid), kind, value, unit, summary)

    def get_pilot(self, s, pid):
        return self.pilots[UUID(str(pid))]

    def confirm_result(self, s, rid):
        cur = self.results[UUID(str(rid))]
        if cur.confirmed:
            raise StoreInvalidTransition("this result is already confirmed")
        self.results[cur.id] = replace(cur, confirmed_by=UUID(s.user_id), confirmed_at=NOW)
        return self.results[cur.id]

    def list_results(self, s, pid, *, confirmed_only=False):
        return [r for r in self.results.values() if r.pilot_id == pid and (r.confirmed or not confirmed_only)]


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    plans = FakePlans(db)
    monkeypatch.setattr(store, "plans", plans, raising=False)
    pst = FakePilotStore()
    monkeypatch.setattr(routes, "_store", lambda: pst)
    client, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "review:write"}))
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Plant North")
    line = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    other = db.insert(s, "line", plant_id=plant.id, name="Line 2")
    p = _Pilot(id=uuid4(), line_id=line.id)
    pst.pilots[p.id] = p
    return {"client": client, "db": db, "plans": plans, "pilots": pst, "s": s, "plant": plant, "line": line,
            "other": other, "pilot": p}


def plan_for(env, line, criteria=("discontinued_no_spare", "stop_hours_avoided"), status="active"):
    pl = env["plans"].create_plan(env["s"], plant_id=env["plant"].id, line_id=line.id, kind="pilot", lines=1,
                                  start_date=date(2027, 1, 4), end_date=date(2027, 2, 2), amount=0, currency="USD",
                                  calculator_version="test")
    env["plans"].set_criteria(env["s"], pl.id, [(k, 5.0) for k in criteria])
    for step in {"proposed": (), "active": ("active",), "ended": ("active", "ended")}[status]:
        env["plans"].set_status(env["s"], pl.id, step)
    return pl


def crit(env, plan, key):
    return next(c for c in env["plans"].criteria(env["s"], plan.id) if c.criterion == key)


def test_confirmed_result_posts_evidence_to_the_matching_criterion(env):
    plan = plan_for(env, env["line"])
    env["pilots"].add(env["pilot"], "parts_found", 4, "parts", "Found 4 parts", confirmed=True)
    r = env["pilots"].add(env["pilot"], "parts_found", 3, "parts", "Found 3 more parts")
    env["pilots"].add(env["pilot"], "parts_found", 9, "parts", "Not confirmed yet")
    got = env["client"].post(f"/pilot-results/{r.id}/confirm")
    assert got.status_code == 200, got.text
    c = crit(env, plan, "discontinued_no_spare")
    assert c.observed == 7.0                                  # only confirmed results count
    assert [(e["text"], e["value"], e["ref"]) for e in c.evidence] == [
        ("Pilot tracker, confirmed result: Found 3 more parts", 7.0, f"pilot_result:{r.id}")]
    assert crit(env, plan, "stop_hours_avoided").evidence == []
    assert c.met is None and c.confirmed_at is None           # a person still confirms the criterion


def test_stop_avoided_hours_post_to_hours_avoided(env):
    plan = plan_for(env, env["line"])
    r = env["pilots"].add(env["pilot"], "stop_avoided", 6, "hours", "Avoided a 6-hour stop")
    assert env["client"].post(f"/pilot-results/{r.id}/confirm").status_code == 200
    assert crit(env, plan, "stop_hours_avoided").observed == 6.0


@pytest.mark.parametrize("kind,unit", [("knowledge_added", "count"), ("stop_avoided", "usd"), ("other", "parts")])
def test_results_with_no_matching_criterion_post_nothing(env, kind, unit):
    plan = plan_for(env, env["line"])
    r = env["pilots"].add(env["pilot"], kind, 2, unit, "Something else")
    assert env["client"].post(f"/pilot-results/{r.id}/confirm").status_code == 200
    assert all(c.evidence == [] for c in env["plans"].criteria(env["s"], plan.id))


def test_only_the_lines_active_pilot_plan_with_that_criterion_gets_it(env):
    other_line = plan_for(env, env["other"])
    ended = plan_for(env, env["line"], status="ended")
    no_crit = plan_for(env, env["line"], criteria=("mttr_repeat_faults", "stop_hours_avoided"))
    r = env["pilots"].add(env["pilot"], "parts_found", 2, "parts", "Found 2 parts")
    assert env["client"].post(f"/pilot-results/{r.id}/confirm").status_code == 200
    for pl in (other_line, ended, no_crit):
        assert all(c.evidence == [] for c in env["plans"].criteria(env["s"], pl.id))


def test_no_plan_still_confirms(env):
    r = env["pilots"].add(env["pilot"], "parts_found", 2, "parts", "Found 2 parts")
    got = env["client"].post(f"/pilot-results/{r.id}/confirm")
    assert got.status_code == 200 and got.json()["confirmed"] is True


def test_referred_plant_names_its_integrator(env):
    assert routes._integrator(env["s"], env["plant"].id) is None
    env["plans"].set_referral(env["s"], env["plant"].id, integrator="Northwind Controls", code="NWC-2027")
    assert routes._integrator(env["s"], env["plant"].id) == "Northwind Controls"
    assert routes._integrator(FakeSession(TENANT_B, USER_A), env["plant"].id) is None


def test_line_health_pdf_and_xlsx_are_cobranded_for_a_referred_plant():
    plain = render_health_pdf(health(), plant="Akron", company="Pilot Plastics", labels=LABELS)
    co = render_health_pdf(health(), plant="Akron", company="Pilot Plastics", labels=LABELS,
                           integrator="Northwind Controls")
    assert co == render_health_pdf(health(), plant="Akron", company="Pilot Plastics", labels=LABELS,
                                   integrator="Northwind Controls")
    assert b"Prepared with Northwind Controls, your system integrator, and Racklore" in co
    assert b"Northwind" not in plain
    x = render_health_xlsx(health(), plant="Akron", company="Pilot Plastics", labels=LABELS,
                           integrator="Northwind Controls")
    summary = {row[0]: row[1] for row in load_workbook(io.BytesIO(x))["Summary"].iter_rows(values_only=True) if row[0]}
    assert summary["System integrator"] == "Northwind Controls"
    plain_x = render_health_xlsx(health(), plant="Akron", company="Pilot Plastics", labels=LABELS)
    assert "System integrator" not in {row[0] for row in load_workbook(io.BytesIO(plain_x))["Summary"].iter_rows(values_only=True)}
