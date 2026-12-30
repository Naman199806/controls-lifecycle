"""Coverage for api.routes.changeovers (brief 267): load(), the read routes, save routes and the offline sync.
No Postgres: store.changeovers is a mock repo fed from the synthetic sample of test_changeovers_routes."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import store
from store.errors import StoreInvalidInput, StoreNotFound

from api.routes import changeovers as routes
from cov267_api_helpers import READ, WRITE, client_for, install_session
from test_changeovers_routes import NOW, STEP_DEFS, sample_data
from v3_harness import TENANT_B, USER_B, principal

LINE = uuid.uuid4()
RUN = uuid.uuid4()


@pytest.fixture
def env(monkeypatch):
    install_session(monkeypatch)
    data = sample_data()
    db = MagicMock(name="changeovers")
    db.line_ref.return_value = {**data["line"], "plant_id": "p1"}
    db.get_setting.return_value = data["setting"]
    db.signals.side_effect = lambda s, cid, addr, a, b, every=False: data["products"] if addr.endswith("Recipe") else data["counts"]
    db.value_before.return_value = None
    db.clock.return_value = (None, None)
    db.found_state.return_value = (None, [])
    db.stored.return_value = []
    db.changeover_stops.return_value = []
    db.runs.return_value = data["runs"]
    db.templates.return_value = data["templates"]
    db.smed_projects.return_value = data["projects"]
    db.connection_options.return_value = data["connections"]
    monkeypatch.setattr(store, "changeovers", db, raising=False)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    c, who = client_for(routes.router, scopes=WRITE)
    return c, who, db, data


def _op(op="start", **kw):
    d = dict(client_id="client-001", op=op, run_id=str(RUN), line_id=str(LINE), at=(NOW - timedelta(minutes=1)).isoformat(),
             from_product=" A ", to_product=" B ", step_id="drain")
    d.update(kw)
    return d


def test_overview_reads_signals_and_builds_the_log(env):
    c, _, db, _ = env
    b = c.get(f"/lines/{LINE}/changeovers", params={"days": 60}).json()
    assert len(b["log"]) > 0 and b["end_rule"].startswith("Starts at the last good part") and b["days"] == 60
    assert db.signals.call_count == 2 and db.changeover_stops.call_args.args[2] == "p1"
    assert b["connections"][0]["label"] == "Line 4 OPC UA"
    for bad in (6, 181):
        assert c.get(f"/lines/{LINE}/changeovers", params={"days": bad}).status_code == 422


def test_overview_without_a_setting_or_connection_reads_no_signals(env):
    c, _, db, data = env
    db.get_setting.return_value = None
    b = c.get(f"/lines/{LINE}/changeovers").json()
    assert db.signals.call_count == 0 and b["setting"] is None and "90%" in b["end_rule"]
    assert {e["source"] for e in b["log"]} == {"floor"}
    db.get_setting.return_value = {**data["setting"], "connection_id": None}
    assert c.get(f"/lines/{LINE}/changeovers").status_code == 200 and db.signals.call_count == 0
    db.get_setting.return_value = {**data["setting"], "product_address": None, "count_address": None}
    assert c.get(f"/lines/{LINE}/changeovers").status_code == 200 and db.signals.call_count == 0


def test_unknown_line_is_404(env):
    c, _, db, _ = env
    db.line_ref.side_effect = StoreNotFound("line not found")
    assert c.get(f"/lines/{LINE}/changeovers").status_code == 404
    assert c.get(f"/lines/{LINE}/changeovers/floor").status_code == 404


def test_floor_lists_open_runs_only(env):
    c, _, db, data = env
    open_run = {**data["runs"][-1], "id": "open", "started_at": NOW - timedelta(minutes=5), "finished_at": None, "taps": []}
    db.runs.return_value = [*data["runs"], open_run]
    b = c.get(f"/lines/{LINE}/changeovers/floor").json()
    assert [r["run_id"] for r in b["open_runs"]] == ["open"] and "1 L" in b["products"]


def test_save_setting_template_and_project_link(env):
    c, _, db, _ = env
    assert c.put(f"/lines/{LINE}/changeovers/settings", json={"ideal_rate_per_min": 10}).json() == {"saved": True}
    assert db.save_setting.call_args.args[2:] == (uuid.UUID(principal().user_id), {
        "connection_id": None, "product_address": None, "count_address": None, "ideal_rate_per_min": 10.0,
        "target_pct": 90.0, "sustain_minutes": 5.0, "ideal_by_product": {}})
    body = {"from_product": " A ", "to_product": "B ", "planned_minutes": 30, "steps": STEP_DEFS}
    assert c.put(f"/lines/{LINE}/changeovers/templates", json=body).status_code == 200
    assert db.save_template.call_args.args[2:4] == ("A", "B")
    pid = uuid.uuid4()
    assert c.post(f"/lines/{LINE}/changeovers/projects", json={"project_id": str(pid), "from_product": "A"}).status_code == 200
    assert db.link_project.call_args.args[2] == pid
    db.save_setting.side_effect = StoreNotFound("line not found")
    assert c.put(f"/lines/{LINE}/changeovers/settings", json={"ideal_rate_per_min": 10}).status_code == 404


@pytest.mark.parametrize("path,body", [
    ("settings", {"ideal_rate_per_min": 10, "target_pct": 101}), ("settings", {"ideal_rate_per_min": 10, "sustain_minutes": 0.5}),
    ("settings", {"ideal_rate_per_min": 10, "sustain_minutes": 121}), ("settings", {"ideal_rate_per_min": 2_000_000}),
    ("templates", {"steps": [{"id": "", "name": "n", "kind": "internal"}]}),
    ("templates", {"steps": [{"id": "a", "name": "n", "kind": "internal", "target_minutes": 0}]}),
    ("templates", {"planned_minutes": 1441, "steps": []}), ("templates", {"steps": [STEP_DEFS[0]] * 61}),
    ("projects", {"project_id": "nope"}),
])
def test_save_validation(env, path, body):
    c, _, _, _ = env
    method = c.post if path == "projects" else c.put
    assert method(f"/lines/{LINE}/changeovers/{path}", json=body).status_code == 422


def test_read_only_callers_cannot_save_even_past_the_dependency(env):
    c, who, db, _ = env
    who.current = principal(scopes=READ)
    assert c.put(f"/lines/{LINE}/changeovers/settings", json={"ideal_rate_per_min": 10}).status_code == 403
    assert c.post("/changeovers/sync", json={"items": [_op()]}).status_code == 403
    db.save_setting.assert_not_called()


def test_sync_each_op_saves_or_reports_a_duplicate(env):
    c, _, db, _ = env
    ops = [_op("start"), _op("step", client_id="client-002"), _op("undo", client_id="client-003"),
           _op("finish", client_id="client-004"), _op("details", client_id="client-005", crew="Crew A", notes="n",
                                                         planned_minutes=20)]
    out = c.post("/changeovers/sync", json={"items": ops}).json()["results"]
    assert [x["status"] for x in out] == ["saved"] * 5
    assert db.start_run.call_args.kwargs["from_product"] == "A" and db.start_run.call_args.kwargs["to_product"] == "B"
    assert db.add_tap.call_args_list[1].kwargs["undo"] is True and db.add_tap.call_args_list[0].kwargs["undo"] is False
    fin, det = db.update_run.call_args_list
    assert "finished_at" in fin.args[2] and det.args[2] == {"crew": "Crew A", "notes": "n", "planned_minutes": 20.0}
    db.start_run.return_value = False
    db.add_tap.return_value = False
    again = c.post("/changeovers/sync", json={"items": [ops[0], ops[1]]}).json()["results"]
    assert [x["status"] for x in again] == ["duplicate", "duplicate"]


def test_bug_sync_future_or_untimed_op_was_a_500_not_a_rejected_result(env, monkeypatch):
    c, _, db, _ = env
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    real_now = datetime.now(timezone.utc)
    ops = [_op("start", at="2026-12-14T11:00:00"),                       # no time zone
           _op("start", client_id="client-002", at=future),              # in the future
           _op("step", client_id="client-003", step_id=None),            # a tick needs a step
           _op("details", client_id="client-004", at=(real_now - timedelta(minutes=1)).isoformat())]
    monkeypatch.setattr(routes, "_now", lambda: real_now)
    out = c.post("/changeovers/sync", json={"items": ops}).json()["results"]
    assert [x["status"] for x in out] == ["rejected", "rejected", "rejected", "saved"]
    assert "future" in out[0]["message"] and "step" in out[2]["message"]
    db.update_run.side_effect = StoreInvalidInput("run is finished")
    assert c.post("/changeovers/sync", json={"items": [ops[3]]}).json()["results"][0]["message"] == "run is finished"


def test_sync_validation(env):
    c, _, _, _ = env
    assert c.post("/changeovers/sync", json={"items": []}).status_code == 422
    assert c.post("/changeovers/sync", json={"items": [_op()] * 101}).status_code == 422
    assert c.post("/changeovers/sync", json={"items": [_op(client_id="short")]}).status_code == 422
    assert c.post("/changeovers/sync", json={"items": [_op(op="explode")]}).status_code == 422
    assert c.post("/changeovers/sync", json={"items": [_op(planned_minutes=0)]}).status_code == 422


def test_shift_name_is_blank_for_a_broken_calendar_and_found_for_a_good_one():
    line = {"tz": "UTC", "shifts": [{"name": "A", "start": "06:00", "end": "14:00"}]}
    assert routes._shift_name(line, NOW.replace(hour=7)) == "A"
    assert routes._shift_name({"tz": "UTC", "shifts": []}, NOW) == ""
    assert routes._shift_name({"tz": "Not/AZone", "shifts": line["shifts"]}, NOW) == ""
    assert routes._shift_name({"tz": "UTC", "shifts": [{"name": "A", "start": "x", "end": "y"}]}, NOW) == ""


def test_user_helper_handles_a_keyless_caller():
    assert routes._user(principal(user=None)) is None


def test_cross_tenant_line_is_hidden(env):
    c, who, db, _ = env
    db.line_ref.side_effect = lambda s, lid: (_ for _ in ()).throw(StoreNotFound("line not found")) \
        if s.tenant_id == TENANT_B else {"id": "l", "name": "L", "plant_id": "p", "tz": "UTC", "shifts": []}
    assert c.get(f"/lines/{LINE}/changeovers/floor").status_code == 200
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get(f"/lines/{LINE}/changeovers/floor").status_code == 404
