"""Coverage for api.routes.org: the write routes, the CSV import path, undo and dotted-line changes, the chart opener, and
tenant isolation, over the in-memory sample org (store.org_fake) with the store writes recorded. Real-database writes:
tests/e2e/test_org_chart.py."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

import pytest
import store
from store import audit
from store.errors import StoreInvalidInput, StoreNotFound
from store.org import Department, OrgSnapshot
from store.org_fake import FakeOrg

from api.routes import org as routes
from cov267_api import install_session
from v3_harness import TENANT_A, TENANT_B, USER_B, make_client, principal

DIRECTORY = {
    "plants": [{"id": "plant-akron", "name": "Akron"}, {"id": "plant-dayton", "name": "Dayton"}],
    "lines": [{"id": "line-a1", "name": "Filler line 1", "plant_id": "plant-akron"},
              {"id": "line-d1", "name": "Filler line 1", "plant_id": "plant-dayton"}],
    "machines": [], "projects": [{"id": "proj-cap-launch", "name": "Cap launch"}], "teams": [],
    "members": [{"id": "u-member", "name": None}],
}
EMPTY_DIRECTORY = {k: [] for k in DIRECTORY}


class Calls(list):
    def of(self, name):
        return [c for c in self if c[0] == name]


@pytest.fixture
def api(monkeypatch):
    orgs = {TENANT_A: FakeOrg(), TENANT_B: OrgSnapshot(departments=[Department(f"d-{k}", k, k, "company", None, False)
                                                                   for k in ("production",)], positions=[], dotted=[],
                                                       ownerships=[], people={}, project_owners={}, admins={USER_B})}
    calls = Calls()

    @contextmanager
    def open_(p):
        yield N(user_id=p.user_id, tenant_id=p.tenant_id), orgs[p.tenant_id]

    monkeypatch.setattr(routes, "_open", open_)
    monkeypatch.setattr(routes.store_org, "directory", lambda s: DIRECTORY if s.tenant_id == TENANT_A else EMPTY_DIRECTORY)
    monkeypatch.setattr(routes.store_org, "load", lambda s: orgs[s.tenant_id])
    monkeypatch.setattr(routes.store_org, "history", lambda s, uid: [
        {"title": "Tech", "level": "individual", "department_id": None, "plant_id": None, "manager_user_id": "u-maint.akron",
         "started_at": "2026-01-01", "ended_at": None},
        {"title": "Op", "level": "individual", "department_id": None, "plant_id": None, "manager_user_id": None,
         "started_at": "2025-01-01", "ended_at": "2026-01-01"}])
    for name in ("create_position", "update_position", "move", "delete_position", "set_dotted", "set_ownership"):
        monkeypatch.setattr(routes.store_org, name, lambda s, *a, _n=name, **k: calls.append((_n, a, k)) or "new-seat")
    monkeypatch.setattr(routes.store_org, "set_department",
                        lambda s, key, **k: calls.append(("set_department", key, k)) or Department(f"dept-{key}", key, k.get("name") or key, "company", None,
                                                                                    bool(k.get("hidden"))))
    monkeypatch.setattr(routes.store_org, "apply_import", lambda s, items: calls.append(("apply", list(items))) or {"created": len(items), "updated": 0})
    monkeypatch.setattr(routes.audit, "record", lambda s, action, **k: calls.append(("audit", action, k)))
    install_session(monkeypatch)
    client, who = make_client(routes.router)
    who.current = principal(user="u-dana.ortiz")
    return N(c=client, who=who, org=orgs[TENANT_A], calls=calls, orgs=orgs)


def seat(api, slug):
    return f"p-{slug}"


# ---- opener ------------------------------------------------------------------------------------------------------

def test_open_claims_the_chart_entry_by_email_then_loads(monkeypatch):
    import api.routes.org as mod

    seen = []

    @contextmanager
    def service(engine):
        yield "svc"

    monkeypatch.setattr(store, "service_session", service)
    monkeypatch.setattr(mod, "get_engine", lambda: object())
    monkeypatch.setattr(mod.store_org, "claim", lambda ss, t, u, e: seen.append((ss, t, u, e)))
    monkeypatch.setattr(mod.store_org, "Org", lambda s: ("org", s.user_id))
    install_session(monkeypatch)
    from dataclasses import replace
    p = replace(principal(), email="Ana@Example.com")
    with mod._open(p) as (s, org):
        assert org == ("org", p.user_id)
    assert seen == [("svc", p.tenant_id, p.user_id, "Ana@Example.com")]
    seen.clear()
    with mod._open(principal()) as (s, org):                  # no email: nothing to claim
        pass
    assert seen == []


# ---- reads -------------------------------------------------------------------------------------------------------

def test_history_names_the_manager_and_is_subtree_only(api):
    body = api.c.get("/org/people/u-tech.one/history").json()
    assert body["items"][0]["manager_name"] == "Morgan Diaz" and body["items"][1]["manager_name"] is None
    api.who.current = principal(user="u-tech.two")
    assert api.c.get("/org/people/u-tech.one/history").status_code == 404


def test_org_health_lists_members_without_a_chart_entry(api):
    h = api.c.get("/org/health").json()
    assert h["counts"]["vacant_positions"] == 1
    assert any(x["name"] == "A member with no name" for x in h.get("people_without_department", []))


def test_the_other_company_sees_its_own_empty_chart(api):
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    body = api.c.get("/org").json()
    assert body["positions"] == [] and body["me"]["can_edit"] is True and body["targets"]["lines"] == []
    assert api.c.get("/org/people/u-tech.one").status_code == 404
    api.who.current = principal(tenant=TENANT_B, user="u-nobody")
    assert api.c.get("/org/people/u-tech.one/history").status_code == 404
    assert api.c.get("/org").json()["positions"] == []
    assert api.c.get("/org/health").status_code == 403


# ---- writes ------------------------------------------------------------------------------------------------------

def test_position_crud_is_audited(api):
    uid = str(uuid4())
    r = api.c.post("/org/positions", json={"title": "Tech", "level": "individual", "department": "maintenance", "user_id": uid})
    assert r.status_code == 201 and r.json() == {"id": "new-seat"}
    assert api.calls.of("create_position")[0][2]["user_id"] == uid                 # UUIDs are passed as text
    sid = seat(api, "tech.one")
    assert api.c.patch(f"/org/positions/{uuid4()}", json={"title": "Lead", "vacate": True}).status_code == 204
    changes = api.calls.of("update_position")[0][1][1]
    assert changes == {"title": "Lead", "vacate": True}
    assert api.c.delete(f"/org/positions/{sid}").status_code == 204
    assert api.c.put(f"/org/positions/{sid}/dotted-lines", json={"items": [{"target_kind": "line", "target_id": "line-a1"}]}).status_code == 204
    assert api.c.put(f"/org/positions/{sid}/ownership", json={"items": [{"kind": "line", "target_id": "line-a1"}]}).status_code == 204
    assert api.calls.of("set_dotted")[0][1][1] == [("line", "line-a1")]
    assert api.calls.of("set_ownership")[0][1][1] == [("line", "line-a1")]
    actions = [c[1] for c in api.calls.of("audit")]
    assert actions == ["org.position_created", "org.position_changed", "org.position_removed",
                       "org.dotted_lines_changed", "org.ownership_changed"]


def test_write_body_validation(api):
    assert api.c.post("/org/positions", json={"title": "", "level": "individual"}).status_code == 422
    assert api.c.post("/org/positions", json={"title": "x", "level": "emperor"}).status_code == 422
    assert api.c.post("/org/positions", json={"title": "x", "user_id": "nope"}).status_code == 422
    assert api.c.patch("/org/positions/not-a-uuid", json={}).status_code == 422
    sid = seat(api, "tech.one")
    assert api.c.put(f"/org/positions/{sid}/dotted-lines", json={"items": [{"target_kind": "galaxy", "target_id": "x"}]}).status_code == 422
    assert api.c.put(f"/org/positions/{sid}/ownership", json={"items": [{"kind": "line", "target_id": ""}]}).status_code == 422
    assert api.c.put("/org/departments/production", json={"name": ""}).status_code == 422
    assert api.c.post("/org/import/preview", json={"csv": ""}).status_code == 422
    assert api.c.post("/org/import/apply", json={}).status_code == 422


def test_store_errors_become_404_and_422(api, monkeypatch):
    def not_found(s, *a, **k):
        raise StoreNotFound("position not found")

    def invalid(s, *a, **k):
        raise StoreInvalidInput("that would make a loop")

    monkeypatch.setattr(routes.store_org, "delete_position", not_found)
    monkeypatch.setattr(routes.store_org, "move", invalid)
    assert api.c.delete(f"/org/positions/{uuid4()}").status_code == 404
    assert api.c.post(f"/org/positions/{seat(api, 'tech.one')}/move", json={"reports_to_position_id": str(uuid4())}).status_code == 422


def test_move_records_from_and_to(api):
    sid, to = seat(api, "sup.filler"), uuid4()
    assert api.c.post(f"/org/positions/{sid}/move", json={"reports_to_position_id": str(to)}).status_code == 204
    audited = api.calls.of("audit")[-1]
    assert audited[1] == "org.position_moved" and audited[2]["detail"]["to"] == str(to)
    assert api.calls.of("move")[0][1][1] == str(to)
    assert api.c.post(f"/org/positions/{sid}/move", json={}).status_code == 204
    assert api.calls.of("move")[1][1][1] is None
    assert api.c.post("/org/positions/unknown-seat/move", json={}).status_code == 204       # recorded without a "from"


def test_department_rename(api):
    r = api.c.put("/org/departments/production", json={"name": "Manufacturing", "hidden": True, "plant_id": str(uuid4())})
    assert r.status_code == 200 and r.json()["name"] == "Manufacturing"
    assert api.calls.of("set_department")[0][2]["plant_id"] is not None
    assert api.c.put("/org/departments/quality", json={"hidden": False}).json()["hidden"] is False
    assert api.calls.of("set_department")[1][2]["plant_id"] is None


# ---- CSV ---------------------------------------------------------------------------------------------------------

GOOD_CSV = ("email,title,department,plant,manager_email,dotted_line,name\n"
            "new.tech@sample.example,Tech,maintenance,Akron,maint.akron@sample.example,line:Filler line 1;project:Cap launch;area:Packaging hall,New T\n"
            "second@sample.example,Operator,production,Dayton,,line:Filler line 1,\n")


def test_csv_preview_then_apply_resolves_names_to_ids(api):
    p = api.c.post("/org/import/preview", json={"csv": GOOD_CSV}).json()
    assert p["ok"] is True and len(p["rows"]) == 2 and p["rows"][0]["dotted"][0] == {"kind": "line", "label": "Filler line 1"}
    r = api.c.post("/org/import/apply", json={"csv": GOOD_CSV})
    assert r.status_code == 200 and r.json()["created"] == 2
    items = api.calls.of("apply")[0][1]
    first, second = items
    assert first["plant_id"] == "plant-akron" and first["dotted"] == [("line", "line-a1"), ("project", "proj-cap-launch"), ("area", "Packaging hall")]
    assert second["dotted"] == [("line", "line-d1")]                               # the line of the person's own plant
    assert [c[1] for c in api.calls.of("audit")] == ["org.imported"]


def test_csv_with_errors_is_refused_and_writes_nothing(api):
    bad = "email,title,department\nx@sample.example,Tech,finance\n"
    r = api.c.post("/org/import/apply", json={"csv": bad})
    assert r.status_code == 422 and api.calls.of("apply") == []
    assert api.c.post("/org/import/preview", json={"csv": "nonsense"}).json()["ok"] is False


# ---- move preview, undo, dotted lines ----------------------------------------------------------------------------------

def move_entry(position, frm, to, minutes=2, action="org.position_moved"):
    return N(action=action, at=datetime.now(timezone.utc) - timedelta(minutes=minutes), target_id=position,
             detail={"from": frm, "to": to})


def test_undo_puts_the_position_back(api, monkeypatch):
    sid = seat(api, "sup.filler")
    current = api.org.by_id[sid].reports_to_position_id
    monkeypatch.setattr(routes.audit, "search", lambda s, f, limit: N(items=[move_entry(sid, "p-sam.reyes", current)]))
    assert api.c.post(f"/org/positions/{sid}/move/undo").status_code == 204
    assert api.calls.of("move")[0][1][1] == "p-sam.reyes"
    assert api.calls.of("audit")[-1][1] == "org.position_move_undone"


def test_undo_refusals(api, monkeypatch):
    sid = seat(api, "sup.filler")
    current = api.org.by_id[sid].reports_to_position_id
    monkeypatch.setattr(routes.audit, "search", lambda s, f, limit: N(items=[]))
    assert api.c.post(f"/org/positions/{sid}/move/undo").status_code == 422             # nothing to undo
    monkeypatch.setattr(routes.audit, "search", lambda s, f, limit: N(items=[move_entry(sid, "a", current, minutes=30)]))
    assert api.c.post(f"/org/positions/{sid}/move/undo").status_code == 422             # too late
    assert api.c.post("/org/positions/nope/move/undo").status_code == 404
    api.who.current = principal(user="u-tech.one")
    assert api.c.post(f"/org/positions/{sid}/move/undo").status_code == 403             # not an admin of the chart
    assert api.c.get(f"/org/positions/{sid}/move-preview").status_code == 403


def test_dotted_line_add_and_remove(api):
    sid, other = seat(api, "tech.one"), seat(api, "sup.filler")
    assert api.c.post(f"/org/positions/{sid}/dotted-lines/add", json={"target_kind": "area", "target_id": f"position:{other}"}).status_code == 204
    sent = api.calls.of("set_dotted")[0][1][1]
    assert ("line", "line-a1") in sent and ("area", f"position:{other}") in sent
    assert api.calls.of("audit")[-1][1] == "org.dotted_line_added"
    assert api.c.post(f"/org/positions/{sid}/dotted-lines/remove", json={"target_kind": "line", "target_id": "line-a1"}).status_code == 204
    assert ("line", "line-a1") not in api.calls.of("set_dotted")[1][1][1]
    assert api.calls.of("audit")[-1][1] == "org.dotted_line_removed"
    assert api.c.post(f"/org/positions/{sid}/dotted-lines/add", json={"target_kind": "area", "target_id": f"position:{sid}"}).status_code == 422
    assert api.c.post(f"/org/positions/{sid}/dotted-lines/add", json={"target_kind": "area", "target_id": "position:zzz"}).status_code == 422
    assert api.c.post("/org/positions/nope/dotted-lines/add", json={"target_kind": "line", "target_id": "x"}).status_code == 404
    assert api.c.post(f"/org/positions/{sid}/dotted-lines/add", json={"target_kind": "galaxy", "target_id": "x"}).status_code == 422
    api.who.current = principal(user="u-tech.two")
    assert api.c.post(f"/org/positions/{sid}/dotted-lines/remove", json={"target_kind": "line", "target_id": "line-a1"}).status_code == 403


def test_dotted_label_for_a_removed_seat(api):
    assert routes.dotted_label(api.org, "position:gone", {}) == "Removed position"
    vacant = api.org.by_id[seat(api, "vacant.qe")]
    assert routes.dotted_label(api.org, f"position:{vacant.id}", {}) == "Supplier quality engineer"


def test_move_plan_already_there_and_unknown_destination(api):
    sid = seat(api, "sup.filler")
    same = routes.move_plan(api.org, sid, api.org.by_id[sid].reports_to_position_id)
    assert same["ok"] is False and "already reports there" in same["reason"]
    with pytest.raises(StoreNotFound):
        routes.move_plan(api.org, sid, "no-such-seat")
    solo = routes.move_plan(api.org, seat(api, "op.one"), seat(api, "sup.pack"))
    assert solo["sentence"].startswith("Alex Gray moves from")
    assert routes.move_plan(api.org, seat(api, "vacant.qe"), None)["moving"][0]["name"].endswith("(vacant)")
