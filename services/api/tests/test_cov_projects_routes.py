"""Coverage for api.routes.projects (brief 267). No Postgres: a tenant-scoped in-memory projects repo that raises
the real store errors. The result check runs for real on empty MES data (the rule answers "not enough data")."""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as N

import pytest
import store
from store import projects as sp
from store.errors import StoreInvalidInput, StoreNotFound
from store.pagination import Page

from api.routes import projects as routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
TODAY = NOW.date()
WRITE = frozenset({"plant:read", "plant:write"})
READ = frozenset({"plant:read"})
LINE = uuid.uuid4()


class FakeProjects:
    def __init__(self):
        self.rows, self.links, self.miles, self.updates = {}, {}, {}, {}

    def _mine(self, s, table):
        return {k: v for k, (t, v) in table.items() if t == s.tenant_id}

    def create(self, s, line_id, **f):
        if f["title"].strip() == "bad":
            raise StoreInvalidInput("title is not allowed")
        p = sp.Project(id=uuid.uuid4(), line_id=line_id, line_name="Line 1", description=f["description"], title=f["title"],
                       kind=f["kind"], owner_name=f["owner_name"], owner_id=None, sponsor=f["sponsor"],
                       status=f["status"], start_date=f["start_date"], due_date=f["due_date"], budget=f["budget"],
                       actual_cost=f["actual_cost"], kpi=f["kpi"], kpi_baseline=f["kpi_baseline"],
                       kpi_target=f["kpi_target"], machine_ids=f["machine_ids"], completed_on=None, result=None,
                       result_version=None, created_at=NOW, updated_at=NOW)
        self.rows[p.id] = (s.tenant_id, p)
        return p

    def get(self, s, pid):
        got = self._mine(s, self.rows).get(pid)
        if got is None:
            raise StoreNotFound(f"project {pid} not found")
        return got

    def update(self, s, pid, **f):
        p = replace(self.get(s, pid), **f)
        self.rows[pid] = (s.tenant_id, p)
        return p

    def set_status(self, s, pid, status, *, completed_on=None):
        return self.update(s, pid, status=status, completed_on=completed_on)

    def save_result(self, s, pid, result, version):
        return self.update(s, pid, result=result, result_version=version)

    def delete(self, s, pid):
        del self.rows[pid]
        return True

    def list_projects(self, s, *, line_id=None, plant_id=None, status=None, cursor=None, limit=None):
        out = [p for p in self._mine(s, self.rows).values() if status is None or p.status == status]
        return Page(items=out, next_cursor=None)

    def totals(self, s, **kw):
        mine = list(self._mine(s, self.rows).values())
        return sp.Totals(count=len(mine), by_status={}, budget=Decimal(0), actual_cost=Decimal(0))

    def line_downtime_cost(self, s, line_id, machine_ids=()):
        return Decimal("120")

    def add_link(self, s, pid, kind, ref_id):
        self.get(s, pid)
        k = sp.Link(id=uuid.uuid4(), project_id=pid, kind=kind, ref_id=ref_id, title="Linked", created_at=NOW)
        self.links[k.id] = (s.tenant_id, k)
        return k

    def list_links(self, s, pid):
        return [k for k in self._mine(s, self.links).values() if k.project_id == pid]

    def remove_link(self, s, pid, lid):
        return self.links.pop(lid, None) is not None

    def add_milestone(self, s, pid, title, due):
        self.get(s, pid)
        m = sp.Milestone(id=uuid.uuid4(), project_id=pid, title=title, due_date=due, done_on=None, created_at=NOW)
        self.miles[m.id] = (s.tenant_id, m)
        return m

    def update_milestone(self, s, mid, **f):
        got = self._mine(s, self.miles).get(mid)
        if got is None:
            raise StoreNotFound("milestone not found")
        m = replace(got, **f)
        self.miles[mid] = (s.tenant_id, m)
        return m

    def delete_milestone(self, s, mid):
        return self.miles.pop(mid, None) is not None

    def list_milestones(self, s, pid):
        return [m for m in self._mine(s, self.miles).values() if m.project_id == pid]

    def add_update(self, s, pid, kind, body, *, ai_drafted=False, ai_model=None):
        self.get(s, pid)
        u = sp.Update(id=uuid.uuid4(), project_id=pid, kind=kind, body=body, ai_drafted=ai_drafted, ai_model=ai_model, author_id=None,
                      created_at=NOW)
        self.updates.setdefault(pid, []).append((s.tenant_id, u))
        return u

    def list_updates(self, s, pid):
        return [u for t, u in self.updates.get(pid, []) if t == s.tenant_id]


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fake = FakeProjects()
    monkeypatch.setattr(routes, "_repo", lambda: fake)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_projects_now] = lambda: NOW
    who.current = principal(scopes=WRITE)
    s = N(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    plant = store.plants.create(s, "Plant")
    line = store.lines.create(s, plant.id, "Line 1")
    return c, who, fake, N(plant=plant.id, line=line.id)


def _make(c, line, **kw):
    body = {"title": "Faster filler", "kind": "improvement", "owner_name": "Ana", **kw}
    r = c.post(f"/lines/{line}/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _no_mes(monkeypatch):
    from store import kpis
    monkeypatch.setattr(kpis, "runs_for_line", lambda s, line, lo, hi: [])
    monkeypatch.setattr(kpis, "events_for_line", lambda s, line, lo, hi: [])
    import api.reports.line_health as lhm
    monkeypatch.setattr(lhm, "orders_in", lambda s, line, a, b: [])


def test_create_list_and_roll_up(env):
    c, _, _, ids = env
    p = _make(c, ids.line, due_date="2026-12-01", budget=100, actual_cost=150, sponsor="Cy")
    assert p["overdue"] is True and p["over_budget"] is True and p["status"] == "idea" and p["downtime_cost_per_hour"] == 120.0
    assert c.get(f"/lines/{ids.line}/projects").json()["totals"]["count"] == 1
    assert len(c.get(f"/plants/{ids.plant}/projects", params={"status": "idea"}).json()["items"]) == 1
    assert c.get(f"/plants/{ids.plant}/projects", params={"status": "done"}).json()["items"] == []
    assert c.get(f"/lines/{ids.line}/projects", params={"status": "nonsense"}).status_code == 422
    assert c.get(f"/lines/{ids.line}/projects", params={"limit": 201}).status_code == 422
    assert c.get(f"/lines/{uuid.uuid4()}/projects").status_code == 404
    assert c.get(f"/plants/{uuid.uuid4()}/projects").status_code == 404


@pytest.mark.parametrize("bad", [{"title": ""}, {"kind": "moonshot"}, {"budget": -1}, {"kpi": "mttr"},
                                 {"kpi_target": 201}, {"machine_ids": [str(uuid.uuid4())] * 51}, {"status": "done"}])
def test_create_validation(env, bad):
    c, _, _, ids = env
    r = c.post(f"/lines/{ids.line}/projects", json={"title": "T", "kind": "capex", "owner_name": "A", **bad})
    assert r.status_code == 422


def test_store_refusal_is_a_422(env):
    c, _, _, ids = env
    assert c.post(f"/lines/{ids.line}/projects", json={"title": "bad", "kind": "capex", "owner_name": "A"}).status_code == 422


def test_get_update_and_delete(env):
    c, _, _, ids = env
    pid = _make(c, ids.line)["id"]
    assert c.get(f"/projects/{pid}").json()["title"] == "Faster filler"
    upd = c.put(f"/projects/{pid}", json={"title": "Faster", "budget": 10})
    assert upd.status_code == 200 and upd.json()["title"] == "Faster" and upd.json()["budget"] == 10.0
    for required in ("title", "kind", "owner_name", "kpi", "machine_ids"):
        r = c.put(f"/projects/{pid}", json={required: None})
        assert r.status_code == 422, required
    assert c.put(f"/projects/{pid}", json={"description": "x" * 4001}).status_code == 422
    assert c.delete(f"/projects/{pid}").status_code == 204
    assert c.get(f"/projects/{pid}").status_code == 404
    assert c.delete(f"/projects/{pid}").status_code == 404
    assert c.put(f"/projects/{uuid.uuid4()}", json={"title": "x"}).status_code == 404


def test_status_moves_log_an_update(env):
    c, _, fake, ids = env
    pid = _make(c, ids.line)["id"]
    b = c.post(f"/projects/{pid}/status", json={"status": "in_progress"}).json()
    assert b["status"] == "in_progress" and b["updates"][-1]["body"] == "Status set to in progress."
    assert c.post(f"/projects/{pid}/status", json={"status": "bogus"}).status_code == 422
    assert c.post(f"/projects/{uuid.uuid4()}/status", json={"status": "planned"}).status_code == 404


def test_done_needs_a_result_or_a_reason_then_runs_the_check(env, monkeypatch):
    c, _, fake, ids = env
    _no_mes(monkeypatch)
    import store.project_health as ph
    saved = {}
    monkeypatch.setattr(ph, "set_no_result_reason", lambda s, pid, reason: saved.update(pid=pid, reason=reason))
    pid = _make(c, ids.line, kpi_target=85)["id"]
    refused = c.post(f"/projects/{pid}/status", json={"status": "done"})
    assert refused.status_code == 409
    future = c.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": (TODAY + timedelta(days=1)).isoformat()})
    assert future.status_code == 422 and "future" in future.text
    ok = c.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": "2026-12-01",
                                                  "no_result_reason": "  New line, no history  "})
    assert ok.status_code == 200, ok.text
    b = ok.json()
    assert b["status"] == "done" and b["completed_on"] == "2026-12-01"
    assert saved["reason"] == "New line, no history"
    assert "No measurable result: New line, no history" in b["updates"][-1]["body"]
    assert b["result"]["impact"]["label"] == "not_enough_data" and b["result"]["payback"]["status"] != "ok"
    assert b["result"]["downtime"]["baseline"] and b["result_headline"]


def test_recheck_only_runs_on_a_done_project(env, monkeypatch):
    c, _, fake, ids = env
    _no_mes(monkeypatch)
    pid = _make(c, ids.line)["id"]
    assert c.post(f"/projects/{pid}/result-check").status_code == 409
    fake.update(N(tenant_id=principal().tenant_id), uuid.UUID(pid), status="done", completed_on=date(2026, 12, 1))
    again = c.post(f"/projects/{pid}/result-check")
    assert again.status_code == 200 and again.json()["result"]["impact"]["calculator_version"]
    assert c.post(f"/projects/{uuid.uuid4()}/result-check").status_code == 404


def test_links_milestones_and_updates(env):
    c, _, _, ids = env
    pid = _make(c, ids.line)["id"]
    ref = str(uuid.uuid4())
    linked = c.post(f"/projects/{pid}/links", json={"kind": "roadmap_scenario", "ref_id": ref}).json()
    link = linked["links"][0]
    assert link["href"] == f"/lines/{ids.line}/roadmap" and link["title"] == "Linked"
    c.post(f"/projects/{pid}/links", json={"kind": "improvement_proposal", "ref_id": ref})
    c.post(f"/projects/{pid}/links", json={"kind": "workspace_item", "ref_id": ref})
    hrefs = [x["href"] for x in c.get(f"/projects/{pid}").json()["links"]]
    assert hrefs[1] == f"/lines/{ids.line}/proposals" and hrefs[2] == f"/workspace/{ref}"
    assert c.post(f"/projects/{pid}/links", json={"kind": "nope", "ref_id": ref}).status_code == 422
    assert c.delete(f"/projects/{pid}/links/{link['id']}").status_code == 200
    assert c.delete(f"/projects/{pid}/links/{link['id']}").status_code == 404

    ms = c.post(f"/projects/{pid}/milestones", json={"title": "Order parts", "due_date": "2026-12-01"}).json()["milestones"][0]
    assert ms["overdue"] is True
    mid = ms["id"]
    done = c.put(f"/project-milestones/{mid}", json={"done_on": "2026-12-10"}).json()["milestones"][0]
    assert done["done_on"] == "2026-12-10" and done["overdue"] is False
    assert c.put(f"/project-milestones/{mid}", json={"title": None}).status_code == 422
    assert c.put(f"/project-milestones/{mid}", json={"due_date": None}).status_code == 422
    assert c.put(f"/project-milestones/{uuid.uuid4()}", json={"title": "x"}).status_code == 404
    assert c.post(f"/projects/{pid}/milestones", json={"title": "", "due_date": "2026-12-01"}).status_code == 422
    assert c.post(f"/projects/{pid}/milestones", json={"title": "t", "due_date": "soon"}).status_code == 422

    note = c.post(f"/projects/{pid}/updates", json={"body": "Parts ordered"})
    assert note.status_code == 201 and note.json()["updates"][-1]["ai_drafted"] is False
    draft = c.post(f"/projects/{pid}/updates", json={"kind": "summary", "body": "Done", "ai_drafted": True, "ai_model": "m"})
    assert draft.json()["updates"][-1]["ai_model"] == "m"
    assert c.post(f"/projects/{pid}/updates", json={"body": "x", "ai_drafted": True}).status_code == 422
    assert c.post(f"/projects/{pid}/updates", json={"body": ""}).status_code == 422
    assert c.post(f"/projects/{pid}/updates", json={"kind": "poem", "body": "x"}).status_code == 422


def test_delete_milestone_goes_through_the_connection(env, monkeypatch):
    c, _, fake, ids = env
    pid = _make(c, ids.line)["id"]
    mid = c.post(f"/projects/{pid}/milestones", json={"title": "t", "due_date": "2026-12-20"}).json()["milestones"][0]["id"]
    from api.db import tenant_db as real

    class Conn:
        def execute(self, stmt, params):
            known = uuid.UUID(mid) == params["id"]
            return N(first=lambda: N(project_id=uuid.UUID(pid)) if known else None)

    import contextlib

    @contextlib.contextmanager
    def with_conn(principal_):
        with real(principal_) as s:
            s.conn = Conn()
            yield s

    monkeypatch.setattr(routes, "tenant_db", with_conn)
    assert c.delete(f"/project-milestones/{mid}").status_code == 200
    assert c.delete(f"/project-milestones/{mid}").status_code == 404
    assert c.delete(f"/project-milestones/{uuid.uuid4()}").status_code == 404


def test_read_only_callers_cannot_write(env):
    c, who, _, ids = env
    pid = _make(c, ids.line)["id"]
    who.current = principal(scopes=READ)
    mid = uuid.uuid4()
    for method, url, body in (
            ("post", f"/lines/{ids.line}/projects", {"title": "T", "kind": "capex", "owner_name": "A"}),
            ("put", f"/projects/{pid}", {"title": "x"}), ("delete", f"/projects/{pid}", None),
            ("post", f"/projects/{pid}/status", {"status": "planned"}), ("post", f"/projects/{pid}/result-check", None),
            ("post", f"/projects/{pid}/links", {"kind": "workspace_item", "ref_id": str(mid)}),
            ("delete", f"/projects/{pid}/links/{mid}", None),
            ("post", f"/projects/{pid}/milestones", {"title": "t", "due_date": "2026-12-20"}),
            ("put", f"/project-milestones/{mid}", {"title": "t"}), ("delete", f"/project-milestones/{mid}", None),
            ("post", f"/projects/{pid}/updates", {"body": "x"})):
        r = getattr(c, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, url)
    assert c.get(f"/projects/{pid}").status_code == 200


def test_tenant_b_sees_nothing(env):
    c, who, _, ids = env
    pid = _make(c, ids.line)["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get(f"/projects/{pid}").status_code == 404
    assert c.put(f"/projects/{pid}", json={"title": "x"}).status_code == 404
    assert c.delete(f"/projects/{pid}").status_code == 404
    assert c.post(f"/projects/{pid}/updates", json={"body": "x"}).status_code == 404
    assert c.get(f"/lines/{ids.line}/projects").status_code == 404
    assert c.get(f"/plants/{ids.plant}/projects").status_code == 404


def test_get_projects_now_is_utc_and_repo_accessor_is_the_store_module():
    assert routes.get_projects_now().tzinfo == timezone.utc
    assert routes._repo() is sp
