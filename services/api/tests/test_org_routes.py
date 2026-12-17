"""Org chart routes (brief 223) on the in-memory sample org: who sees whom (peers and people above get 404), dotted-line
slices, org health and the CSV preview. Writes on a real database are in tests/e2e/test_org_chart.py."""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.core.permissions import permission_actions
from api.routes import org as routes
from store.org_fake import FakeOrg
from v3_harness import make_client, principal

DIRECTORY = {
    "plants": [{"id": "plant-akron", "name": "Akron"}, {"id": "plant-dayton", "name": "Dayton"}],
    "lines": [{"id": "line-a1", "name": "Filler line 1", "plant_id": "plant-akron"},
              {"id": "line-a2", "name": "Packaging line 2", "plant_id": "plant-akron"},
              {"id": "line-d1", "name": "Extruder 1", "plant_id": "plant-dayton"},
              {"id": "line-d2", "name": "Extruder 2", "plant_id": "plant-dayton"}],
    "machines": [], "projects": [{"id": "proj-cap-launch", "name": "Cap launch"}], "teams": [], "members": [],
}


@pytest.fixture
def api(monkeypatch):
    org = FakeOrg()

    @contextmanager
    def open_(p):
        yield SimpleNamespace(user_id=p.user_id), org

    monkeypatch.setattr(routes, "_open", open_)
    monkeypatch.setattr(routes.store_org, "directory", lambda s: DIRECTORY)
    client, who = make_client(routes.router)

    def as_(slug: str):
        who.current = principal(user=f"u-{slug}")
        return client

    return SimpleNamespace(as_=as_, client=client)


def ids(body):
    return {p["user_id"] for p in body["positions"] if p["user_id"]}


def test_you_see_yourself_and_your_solid_line_only(api):
    body = api.as_("maint.akron").get("/org").json()
    assert ids(body) == {"u-maint.akron", "u-tech.one", "u-tech.two", "u-planner.akron"}
    mine = next(p for p in body["positions"] if p["user_id"] == "u-maint.akron")
    assert mine["reports_to_position_id"] is None and mine["manager_name"] == "Sam Reyes"
    assert body["me"]["sees_all"] is False and body["me"]["can_edit"] is False


@pytest.mark.parametrize("viewer,target", [("tech.one", "tech.two"), ("maint.akron", "qual.akron"),
                                           ("tech.one", "maint.akron"), ("maint.akron", "sam.reyes"),
                                           ("op.four", "op.one")])
def test_peers_and_people_above_you_are_not_found(api, viewer, target):
    c = api.as_(viewer)
    assert c.get(f"/org/people/u-{target}").status_code == 404
    assert c.get(f"/org/people/u-{target}/history").status_code == 404


def test_a_dotted_line_owner_gets_that_slice_and_nothing_else(api):
    c = api.as_("sup.filler")                                   # owns Filler line 1; tech.one is assigned to it
    body = c.get("/org/people/u-tech.one").json()
    assert body["scope"] == "slice" and body["dotted_lines"] == [
        {"kind": "line", "target_id": "line-a1", "label": "Filler line 1"}]
    assert not {"email", "owns", "level", "manager_name"} & set(body)
    assert c.get("/org/people/u-tech.one/history").status_code == 404
    assert c.get("/org/people/u-tech.two").status_code == 404     # assigned to another line
    work = c.get("/org").json()["dotted_work"]
    assert {w["user_id"] for w in work} == {"u-tech.one", "u-ctrl.tech"}


def test_admins_see_everyone(api):
    body = api.as_("dana.ortiz").get("/org").json()
    assert body["me"]["sees_all"] and len(ids(body)) == 39


def test_health_is_for_admins_and_operations(api):
    assert api.as_("maint.akron").get("/org/health").status_code == 403
    h = api.as_("dana.ortiz").get("/org/health").json()
    assert [x["id"] for x in h["lines_without_owner"]] == ["line-d2"]
    assert h["counts"]["vacant_positions"] == 1 and h["counts"]["wide_spans"] == 0


def test_every_write_is_for_owners_and_admins_only():
    writes = [r for r in routes.router.routes if r.methods - {"GET", "HEAD"}]
    assert len(writes) == 12
    assert all(permission_actions(r.dependant) == {"permissions.edit"} for r in writes)
    member = principal(user="u-sam.reyes")
    with pytest.raises(HTTPException) as refused:
        routes.admin(SimpleNamespace(state=SimpleNamespace(_state={})), member,
                     SimpleNamespace(allowed=lambda p, a: False))
    assert refused.value.status_code == 403


def test_csv_preview_reports_errors_and_apply_refuses_them(api, monkeypatch):
    c = api.as_("dana.ortiz")
    csv = ("email,title,department,plant,manager_email,dotted_line\n"
           "new.tech@sample.example,Tech,maintenance,Akron,maint.akron@sample.example,line:Filler line 1\n"
           "bad@sample.example,Tech,finance,Akron,,\n")
    p = c.post("/org/import/preview", json={"csv": csv}).json()
    assert p["ok"] is False and p["error_count"] == 1 and p["rows"][0]["action"] == "create"
    r = c.post("/org/import/apply", json={"csv": csv})
    assert r.status_code == 422
