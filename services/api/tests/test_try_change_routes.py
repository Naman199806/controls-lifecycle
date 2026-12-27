"""Brief 347: try a change from a machine, keep it as a project, read it beside what was measured. In-memory stores,
synthetic MES data, no network, no LLM. The estimate table is covered against Postgres in packages/store/tests."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store

from test_line_sim_routes import END, build, env, model_url  # noqa: F401  (env is a fixture)
from v3_harness import TENANT_B, USER_B, principal

NOW = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)


class FakeProjects:
    def __init__(self, db):
        self.db, self.rows = db, {}

    def create(self, s, line_id, **fields):
        self.db.get(s, "line", line_id)
        p = N(id=uuid4(), line_id=line_id, tenant=s.tenant_id, status=fields.get("status", "idea"), result=None, **{
            k: v for k, v in fields.items() if k != "status"})
        self.rows[p.id] = p
        return p

    def get(self, s, project_id):
        p = self.rows.get(project_id)
        if p is None or p.tenant != s.tenant_id:
            raise store.StoreNotFound(f"project {project_id} not found")
        return p


class FakeEstimates:
    def __init__(self, projects):
        self.projects, self.rows = projects, {}

    def get(self, s, project_id):
        self.projects.get(s, project_id)
        return self.rows.get(project_id)

    def add(self, s, project_id, run_id, estimate):
        self.projects.get(s, project_id)
        row = N(project_id=project_id, run_id=run_id, estimate=estimate, created_at=NOW)
        self.rows[project_id] = row
        return row


@pytest.fixture
def world(env, monkeypatch):  # noqa: F811
    client, who, repo, _, s, ids = env
    projects = FakeProjects(repo.db)
    monkeypatch.setattr(store, "projects", projects, raising=False)
    monkeypatch.setattr(store, "project_estimates", FakeEstimates(projects), raising=False)
    return client, who, repo, projects, ids


def ask(client, ids, machine="filler", **kw):
    body = {"machine_id": str(ids[machine]), "kind": "fewer_stops", "end": END, "days": 7, **kw}
    return client.post(f"/lines/{ids['line']}/try-change", json=body)


def test_the_answer_has_a_range_what_it_rests_on_and_what_was_assumed(world):
    client, _, repo, _, ids = world
    r = ask(client, ids)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["ready"] is True and b["missing"] == [] and b["station_name"] == "Filler PLC cell"
    assert b["reason"].startswith("JAM") and b["amount"] == 50
    e = b["estimate"]
    assert e["oee_points"]["p10"] <= e["oee_points"]["p50"] <= e["oee_points"]["p90"]
    assert e["oee_points"]["p50"] > 0 and e["verdict"] in ("gain", "unclear")
    basis = b["basis"]
    assert (basis["production_days"], basis["production_rows"], basis["stops"], basis["stop_days"]) == (7, 7, 14, 7)
    assert (basis["first_day"], basis["last_day"]) == ("2026-11-24", "2026-11-30")
    assert basis["stop_minutes"] == 280
    codes = [n["code"] for n in b["assumed"]]
    assert "draft_model" in codes and "buffers_none" in codes
    assert b["calibration"]["actual_oee"] > 0
    run = repo.runs[-1][1]
    assert str(run.id) == b["run_id"] and run.kind == "what_if" and run.inputs["try"]["kind"] == "fewer_stops"


def test_the_numbers_are_the_engines(world):
    client, _, _, _, ids = world
    mine = ask(client, ids).json()
    jam = client.get(model_url(ids), params={"end": END, "days": 7}).json()["model"]["stations"][0]["stops"][0]
    build(client, ids)
    engine = client.post(f"/lines/{ids['line']}/simulate", json={"changes": [
        {"kind": "reduce_stop", "station": str(ids["filler"]), "reason_code": jam["reason_code"],
         "reduction": 0.5}]}).json()
    theirs = engine["result"]["delta_oee_points"]
    assert mine["estimate"]["oee_points"] == {k: theirs[k] for k in ("p10", "p50", "p90")}


@pytest.mark.parametrize("kind,extra", [("shorter_stop", {"percent": 30}), ("more_buffer", {"parts": 800})])
def test_the_other_two_choices(world, kind, extra):
    client, _, _, _, ids = world
    b = ask(client, ids, kind=kind, **extra).json()
    assert b["ready"] and b["kind"] == kind and b["amount"] == list(extra.values())[0]


def test_too_little_data_gives_no_number_and_says_what_is_missing(world):
    client, _, repo, _, ids = world
    before = len(repo.runs)
    b = ask(client, ids, machine="press", days=3).json()
    assert b["ready"] is False and b["estimate"] is None and b["run_id"] is None
    assert [n["code"] for n in b["missing"]] == ["few_production_days", "few_stops"]
    assert b["basis"]["stops"] == 3 and len(repo.runs) == before


def test_no_data_at_all(world):
    client, _, _, _, ids = world
    b = ask(client, ids, end="2025-01-01T00:00:00Z").json()
    assert b["estimate"] is None and {"no_production_counts", "no_stops"} <= {n["code"] for n in b["missing"]}
    assert b["basis"]["first_day"] is None


def test_a_saved_model_is_used_and_named(world):
    client, _, _, _, ids = world
    build(client, ids)
    model = client.get(model_url(ids)).json()["model"]
    model["buffers"] = [400]
    client.put(model_url(ids), json={"model": model, "expected_version": 1})
    b = ask(client, ids).json()
    assert b["basis"]["saved_version"] == 2
    assert {"saved_model", "buffers_entered"} <= {n["code"] for n in b["assumed"]}


def test_refusals(world):
    client, who, _, _, ids = world
    assert ask(client, {**ids, "filler": uuid4()}).status_code == 422
    assert ask(client, ids, percent=0).status_code == 422
    assert ask(client, ids, kind="faster").status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert ask(client, ids).status_code == 404


def keep(client, ids, run_id, **kw):
    return client.post(f"/lines/{ids['line']}/try-change/keep",
                       json={"run_id": run_id, "title": "Fewer jams", "owner_name": "Sam Sample", **kw})


def test_keep_saves_the_estimate_with_a_project_and_reads_it_beside_the_measure(world):
    client, _, _, projects, ids = world
    b = ask(client, ids).json()
    r = keep(client, ids, b["run_id"])
    assert r.status_code == 201, r.text
    pid = r.json()["project_id"]
    p = next(iter(projects.rows.values()))
    assert str(p.id) == pid and p.kind == "improvement" and [str(m) for m in p.machine_ids] == [str(ids["filler"])]
    got = client.get(f"/projects/{pid}/estimate").json()
    assert got["estimate"]["oee_points"] == b["estimate"]["oee_points"] and got["station_name"] == "Filler PLC cell"
    assert got["judged"] == "not_measured" and got["measured"] is None
    assert got["basis"]["stops"] == 14 and got["assumed"]

    high = b["estimate"]["oee_points"]["p90"]
    p.status, p.result = "done", {"kpi": "oee", "label": "worse", "delta_points": -1.5, "reason": None,
                                  "before": {"start": "2026-10-01", "end": "2026-10-31"},
                                  "after": {"start": "2026-11-01", "end": "2026-12-01"}}
    got = client.get(f"/projects/{pid}/estimate").json()
    assert got["judged"] == "below" and got["measured"]["delta_points"] == -1.5
    assert got["estimate"]["oee_points"]["p90"] == high                     # the wrong estimate stays
    p.result = {**p.result, "label": "not_enough_data", "delta_points": None, "reason": "4 production days after"}
    got = client.get(f"/projects/{pid}/estimate").json()
    assert got["judged"] == "not_measured" and got["measured"]["reason"] == "4 production days after"


def test_keep_needs_a_try_of_this_line(world):
    client, _, repo, _, ids = world
    build(client, ids)
    plain = client.post(f"/lines/{ids['line']}/simulate", json={"changes": [
        {"kind": "add_machine", "station": str(ids["filler"])}]}).json()
    assert keep(client, ids, plain["id"]).status_code == 422
    assert keep(client, ids, str(uuid4())).status_code == 404
    assert keep(client, ids, plain["id"], owner_name="").status_code == 422


def test_a_project_without_an_estimate_and_another_tenants(world):
    client, who, _, projects, ids = world
    s = N(tenant_id=principal().tenant_id)
    p = projects.create(s, ids["line"], title="Plain")
    got = client.get(f"/projects/{p.id}/estimate").json()
    assert got["estimate"] is None and got["judged"] == "not_measured"
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/projects/{p.id}/estimate").status_code == 404
