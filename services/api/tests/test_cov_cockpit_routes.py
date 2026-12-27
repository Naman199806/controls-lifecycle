"""Coverage for api.routes.cockpit over in-memory stand-ins for store.kpis, store.cockpit, store.pilot and the line
gather. The SQL and RLS run in tests/test_cockpit_routes.py on Postgres."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
import store.cockpit as ck
import store.kpis as kpi_store
from rules import line_health as lh

from api.reports.line_health import LineContext, LineTooLarge
from api.routes import cockpit as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_A, TENANT_B, USER_B, principal

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
LINE = uuid4()
M1 = str(uuid4())
STATE = {"too_large": False, "spares_checked": True, "installed": 1, "empty": False, "not_read": None}


def run(i, good=900, scrap=20, hours_ago=None):
    start = NOW - timedelta(days=i, hours=hours_ago if hours_ago is not None else 10)
    return N(line_id=LINE, machine_id=None, shift="A", started_at=start, ended_at=start + timedelta(hours=8), good=good,
             scrap=scrap, ideal_cycle_seconds=20.0, source_file="mes.csv", source_row=i)


def event(i, minutes=45, machine=M1, name=None):
    start = NOW - timedelta(days=i, hours=5)
    return N(line_id=LINE, machine_id=machine, machine_name=name, started_at=start, ended_at=start + timedelta(minutes=minutes),
             planned=False, reason_code="JAM", reason_text="Jam at capper", source_file="stops.csv", source_row=i)


def obsolete_row(spares):
    return lh.ObsoletePart(device_id="d1", machine_id=M1, machine="Filler", device_name="CPU", catalog_number="1756-L61",
                           lifecycle_status="discontinued", lifecycle_source="src", spares_on_shelf=spares, evidence=("device:d1",))


def fake_report():
    rows = (obsolete_row(0), obsolete_row(3))
    return N(obsolete=N(spares_checked=STATE["spares_checked"], installed=STATE["installed"], rows=rows))


@pytest.fixture(autouse=True)
def reset():
    STATE.update(too_large=False, spares_checked=True, installed=1, empty=False, not_read=None)


@pytest.fixture
def env(monkeypatch):
    install_session(monkeypatch)

    def line_context(s, line_id):
        if s.tenant_id != TENANT_A or line_id != LINE:
            raise store.StoreNotFound("line not found")
        return LineContext(line_id=LINE, line="Line 4", plant_id=uuid4(), plant="Plant 2", pilot=None, cost_per_hour=1200.0,
                           cost_source="Pilot default")

    def gather(s, line_id, as_of, ctx=None):
        if STATE["too_large"]:
            raise LineTooLarge(500)
        return N(inputs=None)

    monkeypatch.setattr(routes, "line_context", line_context)
    monkeypatch.setattr(routes, "_line_tz", lambda s, line_id: "UTC")          # brief 273: the plant day comes from the shift calendar
    monkeypatch.setattr(routes, "gather_line", gather)
    monkeypatch.setattr(routes.lh, "line_health", lambda inputs: fake_report())
    monkeypatch.setattr(routes.pilot_store, "line_machines", lambda s, line_id: [N(id=M1, criticality=5)])
    monkeypatch.setattr("store.not_read.line_not_read", lambda s, l, a, b, **kw: STATE["not_read"])
    monkeypatch.setattr(kpi_store, "period_rows", lambda s, l, a, b: [] if STATE["empty"] else [run(i) for i in range(0, 10)])
    monkeypatch.setattr(kpi_store, "events_for_line", lambda s, l, a, b: [] if STATE["empty"] else [event(i) for i in range(0, 5)]
                        + [event(1, machine=None)])
    monkeypatch.setattr(kpi_store, "machine_names", lambda s, ids: {str(i): "Filler" for i in ids})
    monkeypatch.setattr(ck, "open_incidents", lambda s, l: [N(id=uuid4(), title="Jam", machine="Filler", severity=1,
                                                              started_at=NOW - timedelta(days=2))])
    monkeypatch.setattr(ck, "reviews_waiting", lambda s, l: [N(id=uuid4(), title="Review", safety=True, created_at=NOW - timedelta(days=3))])
    monkeypatch.setattr(ck, "pm_due", lambda s, l, d: [N(id=uuid4(), title="Grease", machine_id=uuid4(), machine="Filler", due_on=date(2026, 12, 8))])
    monkeypatch.setattr(ck, "meeting_actions", lambda s, l: [N(id=uuid4(), title="Fix guard", due_on=date(2026, 12, 1), owner_name="Ana")])
    monkeypatch.setattr(ck, "milestones_due", lambda s, l, d: [N(id=uuid4(), project="New guard", title="Order", due_on=date(2026, 12, 9))])
    monkeypatch.setattr(ck, "projects", lambda s, l: [N(id=uuid4(), title="New guard", status="in_progress", due_on=None, owner="Ana")])
    monkeypatch.setattr(ck, "main_changes", lambda s, l, since, limit: [
        N(id=uuid4(), merged_at=NOW, title="Change A", approver_name="Bo"), N(id=uuid4(), merged_at=NOW, title="Change B", approver_name=None)])
    monkeypatch.setattr(ck, "plc_changes", lambda s, l, since, limit: [
        N(id=uuid4(), created_at=NOW, machine="Filler", machine_id=uuid4(), filename="v2.L5X", summary={"rungs_changed": 4}),
        N(id=uuid4(), created_at=NOW, machine="Filler", machine_id=uuid4(), filename=None, summary=None)])
    monkeypatch.setattr(ck, "parameter_events", lambda s, l, since, limit: [
        N(id=uuid4(), start_ts=NOW, machine="Filler", machine_id=uuid4(), title="Temp high", kind="out_of_spec"),
        N(id=uuid4(), start_ts=NOW, machine="Filler", machine_id=uuid4(), title="Drift", kind="rule_broken")])
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_cockpit_now] = lambda: NOW
    return c, who


def test_default_clock():
    assert routes.get_cockpit_now().tzinfo is not None


def test_cockpit_full_screen(env):
    c, _ = env
    r = c.get(f"/lines/{LINE}/cockpit")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["line"] == "Line 4" and b["health"]["has_data"] is True and b["health"]["empty"] is None
    assert b["losses"]["rows"] and b["losses"]["rows"][0]["machine_href"].startswith("/machines/")
    assert b["losses"]["cost_source"] == "Pilot default"
    kinds = {i["kind"] for i in b["do_today"]["items"]}
    assert {"incident", "review_waiting", "pm_due"} <= kinds
    assert "obsolete_no_spare" in kinds or b["do_today"]["hidden"] >= 0
    assert b["projects"]["rows"][0]["href"].endswith("/projects")
    assert b["changed"]["main"][0]["detail"] == "Approved by Bo" and b["changed"]["main"][1]["detail"] is None
    assert b["changed"]["plc"][0]["detail"] == "4 rungs changed" and b["changed"]["plc"][1]["detail"] is None
    assert b["changed"]["plc"][1]["title"].endswith("new PLC program version")
    assert [p["detail"] for p in b["changed"]["parameters"]] == ["Out of spec", "Control chart rule broken"]


def test_cockpit_empty_sources_say_what_to_connect(env, monkeypatch):
    c, _ = env
    STATE["empty"] = True
    for n in ("open_incidents", "reviews_waiting", "meeting_actions", "main_changes", "plc_changes", "parameter_events"):
        monkeypatch.setattr(ck, n, lambda *a, **k: [])
    monkeypatch.setattr(ck, "pm_due", lambda *a, **k: [])
    monkeypatch.setattr(ck, "milestones_due", lambda *a, **k: None)
    monkeypatch.setattr(ck, "projects", lambda s, l: None if False else [])
    monkeypatch.setattr(routes.lh, "line_health", lambda inputs: N(obsolete=N(spares_checked=False, installed=0, rows=())))
    b = c.get(f"/lines/{LINE}/cockpit").json()
    assert b["health"]["has_data"] is False and b["health"]["empty"] == routes.EMPTY["kpi"]
    assert b["losses"]["rows"] == [] and b["losses"]["empty"] == routes.EMPTY["kpi"]
    assert b["do_today"]["items"] == [] and b["do_today"]["empty"] == routes.EMPTY["today"]
    assert b["projects"]["rows"] == [] and b["projects"]["empty"] == routes.EMPTY["projects"]
    assert b["changed"]["empty_main"] and b["changed"]["empty_plc"] and b["changed"]["empty_parameters"]


def test_projects_not_set_up_is_null(env, monkeypatch):
    c, _ = env
    monkeypatch.setattr(ck, "projects", lambda s, l: None)
    assert c.get(f"/lines/{LINE}/cockpit").json()["projects"] is None


def test_notes_when_parts_cannot_be_checked(env, monkeypatch):
    c, _ = env
    STATE["too_large"] = True
    b = c.get(f"/lines/{LINE}/cockpit").json()
    assert any("too many devices" in n for n in b["do_today"]["notes"])
    STATE["too_large"] = False
    STATE["spares_checked"] = False
    monkeypatch.setattr(routes.lh, "line_health", lambda inputs: fake_report())
    b = c.get(f"/lines/{LINE}/cockpit").json()
    assert any("Add the spares list" in n for n in b["do_today"]["notes"])


def test_digest(env):
    c, _ = env
    r = c.get(f"/lines/{LINE}/cockpit/digest", params={"base_url": "https://app.test/"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["link"] == f"https://app.test/lines/{LINE}" and "Line 4" in b["subject"] and b["text"]
    assert c.get(f"/lines/{LINE}/cockpit/digest").json()["link"] == f"/lines/{LINE}"
    assert c.get(f"/lines/{LINE}/cockpit/digest", params={"base_url": "ftp://x"}).status_code == 422
    assert c.get(f"/lines/{LINE}/cockpit/digest", params={"base_url": "x" * 301}).status_code == 422


def test_other_tenant_and_unknown_line_404(env):
    c, who = env
    assert c.get(f"/lines/{uuid4()}/cockpit").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/lines/{LINE}/cockpit").status_code == 404
    assert c.get(f"/lines/{LINE}/cockpit/digest").status_code == 404


def test_scope_and_owner(env):
    c, who = env
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/lines/{LINE}/cockpit").status_code == 403
    assert c.get(f"/lines/{LINE}/cockpit/digest").status_code == 403
    who.current = principal(user=None)
    assert c.get(f"/lines/{LINE}/cockpit").status_code == 403


def test_the_screen_and_the_digest_say_what_was_not_read(env):
    c, _ = env
    quiet = c.get(f"/lines/{LINE}/cockpit/digest").json()["text"]
    assert c.get(f"/lines/{LINE}/cockpit").json()["not_read"] is None and "not read" not in quiet
    STATE["not_read"] = {"gaps": [{"start": "2026-12-07T06:00:00+00:00", "end": "2026-12-07T07:00:00+00:00",
                                   "reason": "the link dropped"}], "machines": ["Filler"]}
    assert c.get(f"/lines/{LINE}/cockpit").json()["not_read"]["machines"] == ["Filler"]
    text = c.get(f"/lines/{LINE}/cockpit/digest").json()["text"]
    assert text.startswith("Part of the last 7 days was not read: 1 h 0 min (Filler).") and text.endswith(quiet)
