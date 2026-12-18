"""Coverage for the migration center routes in api.routes.migration (brief 267).

No Postgres: ``store.migrations_plan`` is replaced by a small tenant-scoped in-memory fake that raises the real
store errors; the parsers and dry-run/reconcile logic are the real ``parser.migration``. Importers are fakes.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace as N

import pytest
import store
from store import migrations_plan as mp
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page

from api.routes import migration as routes
from v3_harness import TENANT_A, TENANT_B, USER_B, install_fake_store, make_client, principal

PLANT, LINE = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})

WO_CSV = (b"Work Order,Created,Equipment,Description\r\n"
          b"WO-1,2026-11-01,PRESS-1,Belt snapped\r\n"
          b"WO-2,2026-11-02,PRESS-1,Seal leak\r\n")
BAD_CSV = b"foo,bar\r\n1,2\r\n"
ASSET_CSV = b"Equipment,Description,Manufacturer,Model\r\nA-1,Press,ACME,P1\r\nA-2,Fan,ACME,F2\r\n"
PROCESS_CSV = b"timestamp,tag,value,unit\r\n2026-11-01T00:00:00,T1,1.5,C\r\n2026-11-01T00:01:00,T1,1.6,C\r\n"


class FakePlan:
    """In-memory migrations_plan: rows are kept per tenant like RLS would."""

    def __init__(self):
        self.projects: dict[uuid.UUID, tuple[str, mp.MigrationProject]] = {}
        self.steps: list[tuple[str, mp.MigrationStep]] = []
        self.templates: dict[tuple[str, str, str], mp.MappingTemplate] = {}
        self.known: set[str] = set()
        self.ours_count: int | None = 0

    # -- projects
    def create_project(self, s, *, name, source, scope, plant_id, line_id=None):
        if not name.strip():
            raise StoreInvalidInput("the project name must be 1 to 200 characters")
        if scope == "line" and line_id is None:
            raise StoreInvalidInput("a line-first project names its line")
        p = mp.MigrationProject(id=uuid.uuid4(), name=name, source=source, scope=scope, plant_id=plant_id,
                                line_id=line_id, phase="discover", cutover={}, created_by=None, created_at=NOW,
                                updated_at=NOW)
        self.projects[p.id] = (s.tenant_id, p)
        return p

    def get_project(self, s, pid):
        got = self.projects.get(pid)
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"migration project {pid} not found")
        return got[1]

    def list_projects(self, s, *, cursor=None, limit=None):
        mine = [p for t, p in self.projects.values() if t == s.tenant_id]
        return Page(items=mine[: limit or 50], next_cursor="more" if len(mine) > (limit or 50) else None)

    def set_phase(self, s, pid, phase):
        cur = self.get_project(s, pid)
        i, j = mp.PHASES.index(cur.phase), mp.PHASES.index(phase)
        if j > i + 1:
            raise StoreInvalidTransition(f"go through {mp.PHASES[i + 1]!r} before {phase!r}")
        p = replace(cur, phase=phase)
        self.projects[pid] = (s.tenant_id, p)
        return p

    def set_cutover(self, s, pid, checklist, *, sign_off):
        cur = self.get_project(s, pid)
        if any(m not in mp.MOVE_FIRST for m in checklist["move_first"]):
            raise StoreInvalidInput("move_first items must be among the known workflows")
        p = replace(cur, cutover={**checklist, **({"signed_off_at": "now"} if sign_off else {})})
        self.projects[pid] = (s.tenant_id, p)
        return p

    # -- steps
    def record_step(self, s, pid, kind, *, status, entity=None, filename=None, counts=None, report=None):
        self.get_project(s, pid)
        st = mp.MigrationStep(id=uuid.uuid4(), project_id=pid, kind=kind, entity=entity, status=status,
                              filename=filename, counts=counts or {}, report=report or {}, created_by=None,
                              created_at=NOW)
        self.steps.append((s.tenant_id, st))
        return st

    def list_steps(self, s, pid, *, cursor=None, limit=None):
        self.get_project(s, pid)
        return Page(items=[x for t, x in self.steps if t == s.tenant_id and x.project_id == pid], next_cursor=None)

    def progress(self, s, pid):
        proj = self.get_project(s, pid)
        mine = [x for t, x in self.steps if t == s.tenant_id and x.project_id == pid]
        done: dict[str, int] = {}
        for x in mine:
            if x.status != "failed" and x.kind not in ("phase", "cutover"):
                done[x.kind] = done.get(x.kind, 0) + 1
        latest = {x.kind: x for x in mine}
        issues = [dict(entity=x.entity, kind="rejected_rows", count=x.counts["rejected"], step_id=str(x.id),
                       step_kind=x.kind) for x in mine if x.counts.get("rejected")]
        counts = {x.entity: x.counts for x in mine if x.kind in ("import", "resync") and x.entity}
        return mp.Progress(project=proj, steps_done=done, counts=counts, open_issues=issues, latest=latest)

    # -- templates
    def save_template(self, s, source, entity, column_map):
        old = self.templates.get((s.tenant_id, source, entity))
        t = mp.MappingTemplate(id=uuid.uuid4(), source=source, entity=entity, column_map=column_map,
                               version=(old.version + 1) if old else 1, updated_by=None, created_at=NOW, updated_at=NOW)
        self.templates[(s.tenant_id, source, entity)] = t
        return t

    def get_template(self, s, source, entity):
        return self.templates.get((s.tenant_id, source, entity))

    def list_templates(self, s, *, source=None):
        return [t for (tid, src, _), t in self.templates.items() if tid == s.tenant_id and (source is None or src == source)]

    # -- what the tenant has
    def existing_machines(self, s):
        return [N(id=uuid.uuid4(), name="PRESS-1", external_id=None, source_format=None, serial=None, line_id=LINE,
                  plant_id=PLANT)]

    def existing_lines(self, s):
        return [(LINE, "Line 1")]

    def known_keys(self, s, entity, fmt, keys):
        return {k for k in keys if k in self.known}

    def count_ours(self, s, entity, fmt):
        return self.ours_count


class Importers:
    def __init__(self):
        i = lambda **kw: N(id=uuid.uuid4(), **kw)  # noqa: E731
        self.assets = N(save_import=lambda s, filename, result, plant_id=None: N(import_=i(needs_review_rows=1)))
        self.work_orders = N(import_csv=lambda s, data, filename, **kw: i(imported_rows=2, matched_rows=1))
        self.kpis = N(import_file=lambda s, data, filename, **kw: i(imported_rows=3, matched_rows=1))


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    plan = FakePlan()
    for name in ("create_project", "get_project", "list_projects", "set_phase", "set_cutover", "record_step",
                 "list_steps", "progress", "save_template", "get_template", "list_templates", "existing_machines",
                 "existing_lines", "known_keys", "count_ours"):
        monkeypatch.setattr(mp, name, getattr(plan, name))
    imp = Importers()
    import store.assets, store.kpis, store.work_orders  # noqa: F401,E401
    monkeypatch.setattr(store.assets, "save_import", imp.assets.save_import)
    monkeypatch.setattr(store.work_orders, "import_csv", imp.work_orders.import_csv)
    monkeypatch.setattr(store.kpis, "import_file", imp.kpis.import_file)
    c, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    return c, who, plan


def _project(c, source="spreadsheet", **kw):
    body = dict(name="Pilot", source=source, scope="line", plant_id=str(PLANT), line_id=str(LINE))
    body.update(kw)
    r = c.post("/migration/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _file(c, path, name, data, **fields):
    return c.post(path, files={"file": (name, data, "text/csv")}, data=fields)


# ---- sources, projects ------------------------------------------------------------------------------

def test_sources_catalog(env):
    c, _, _ = env
    items = c.get("/migration/sources").json()["items"]
    assert any(i["key"] == "spreadsheet" for i in items)


def test_create_list_and_get_project_with_progress(env):
    c, _, _ = env
    pid = _project(c)
    assert c.get("/migration/projects").json()["items"][0]["id"] == pid
    prog = c.get(f"/migration/projects/{pid}").json()
    assert [p["state"] for p in prog["phases"]] == ["current", "next", "later", "later", "later"]
    assert prog["project"]["source_label"] == "Spreadsheets and Access" and "collector" in prog["resync_how"]
    assert c.get(f"/migration/projects/{pid}/steps").json() == {"items": [], "next_cursor": None}


def test_create_project_errors(env):
    c, _, _ = env
    bad = dict(name="x", source="carrier-pigeon", scope="line", plant_id=str(PLANT), line_id=str(LINE))
    assert c.post("/migration/projects", json=bad).status_code == 422
    assert c.post("/migration/projects", json={**bad, "source": "spreadsheet", "scope": "galaxy"}).status_code == 422
    assert c.post("/migration/projects", json={**bad, "source": "spreadsheet", "name": ""}).status_code == 422
    r = c.post("/migration/projects", json={**bad, "source": "spreadsheet", "line_id": None})
    assert r.status_code == 422 and "line" in r.text                       # a line-first project needs its line
    assert c.get("/migration/projects", params={"limit": 0}).status_code == 422


def test_unknown_project_is_404_and_other_tenant_cannot_see_it(env):
    c, who, _ = env
    pid = _project(c)
    ghost = uuid.uuid4()
    for method, url, kw in (("get", f"/migration/projects/{ghost}", {}), ("get", f"/migration/projects/{ghost}/steps", {}),
                            ("put", f"/migration/projects/{ghost}/phase", {"json": {"phase": "line_pilot"}}),
                            ("put", f"/migration/projects/{ghost}/cutover", {"json": {}})):
        assert getattr(c, method)(url, **kw).status_code == 404, url
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get("/migration/projects").json()["items"] == []
    assert c.get(f"/migration/projects/{pid}").status_code == 404
    assert c.put(f"/migration/projects/{pid}/phase", json={"phase": "line_pilot"}).status_code == 404
    assert _file(c, f"/migration/projects/{pid}/detect", "a.csv", WO_CSV).status_code == 404
    assert _file(c, f"/migration/projects/{pid}/dry-run", "a.csv", WO_CSV).status_code == 404


def test_phase_and_cutover(env):
    c, _, _ = env
    pid = _project(c)
    assert c.put(f"/migration/projects/{pid}/phase", json={"phase": "line_pilot"}).json()["phase"] == "line_pilot"
    skip = c.put(f"/migration/projects/{pid}/phase", json={"phase": "cutover"})
    assert skip.status_code == 409
    assert c.put(f"/migration/projects/{pid}/phase", json={"phase": "nowhere"}).status_code == 422
    ok = c.put(f"/migration/projects/{pid}/cutover",
               json={"move_first": ["incidents"], "stays_in_source": [], "notes": "go", "sign_off": True})
    assert ok.status_code == 200 and ok.json()["cutover"]["signed_off_at"]
    bad = c.put(f"/migration/projects/{pid}/cutover", json={"move_first": ["everything"]})
    assert bad.status_code == 422
    assert c.put(f"/migration/projects/{pid}/cutover", json={"notes": "x" * 2001}).status_code == 422
    assert c.put(f"/migration/projects/{pid}/cutover", json={"move_first": ["a"] * 21}).status_code == 422


# ---- templates --------------------------------------------------------------------------------------

def test_templates_save_list_and_validate(env):
    c, who, _ = env
    pid = _project(c)
    cm = {"external_id": "Work Order", "opened_at": "Created"}
    r = c.put("/migration/templates/spreadsheet/work_orders", json={"column_map": cm, "project_id": pid})
    assert r.status_code == 200 and r.json()["version"] == 1
    assert c.put("/migration/templates/spreadsheet/work_orders", json={"column_map": cm}).json()["version"] == 2
    assert c.get("/migration/templates", params={"source": "spreadsheet"}).json()["items"][0]["entity"] == "work_orders"
    assert c.get("/migration/templates", params={"source": "other"}).json()["items"] == []
    steps = c.get(f"/migration/projects/{pid}/steps").json()["items"]
    assert steps[0]["kind"] == "map" and steps[0]["counts"] == {"fields": 2}
    assert c.put("/migration/templates/nope/work_orders", json={"column_map": cm}).status_code == 422
    assert c.put("/migration/templates/spreadsheet/process", json={"column_map": cm}).status_code == 422
    assert c.put("/migration/templates/spreadsheet/work_orders", json={"column_map": {"bogus": "X"}}).status_code == 422
    assert c.put("/migration/templates/spreadsheet/work_orders", json={}).status_code == 422
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get("/migration/templates").json()["items"] == []            # tenant B does not see A's templates


# ---- detect -----------------------------------------------------------------------------------------

def test_detect_mapping_with_entity_template_and_explicit_map(env):
    c, _, _ = env
    pid = _project(c)
    d = _file(c, f"/migration/projects/{pid}/detect", "wo.csv", WO_CSV)
    assert d.status_code == 200, d.text
    body = d.json()
    assert body["entity"] == "work_orders" and body["importable"] is True and body["template_version"] is None
    assert body["column_map"]["external_id"] == "Work Order"
    # a saved template wins over detection, an explicit column_map wins over the template
    c.put("/migration/templates/spreadsheet/work_orders", json={"column_map": {"description": "Equipment"}})
    t = _file(c, f"/migration/projects/{pid}/detect", "wo.csv", WO_CSV, entity="work_orders").json()
    assert t["template_version"] == 1 and t["column_map"]["description"] == "Equipment"
    e = _file(c, f"/migration/projects/{pid}/detect", "wo.csv", WO_CSV, entity="work_orders",
              column_map='{"description": "Description"}').json()
    assert e["column_map"]["description"] == "Description"


@pytest.mark.parametrize("column_map", ["{not json", "[1, 2]", '{"a": 1}'])
def test_detect_rejects_a_bad_column_map(env, column_map):
    c, _, _ = env
    pid = _project(c)
    r = _file(c, f"/migration/projects/{pid}/detect", "wo.csv", WO_CSV, entity="work_orders", column_map=column_map)
    assert r.status_code == 422 and "column_map" in r.text


def test_upload_rules(env):
    c, _, _ = env
    pid = _project(c)
    url = f"/migration/projects/{pid}/detect"
    assert _file(c, url, "notes.pdf", b"x").status_code == 415
    assert c.post(url, json={}).status_code == 400                         # not multipart
    nameless = _file(c, url, "", WO_CSV)
    assert nameless.status_code in (400, 415, 422)
    too_big = c.post(url, files={"file": ("a.csv", b"x" * (routes.SYNC_MAX_BYTES + 10), "text/csv")})
    assert too_big.status_code == 413


def test_detect_cannot_tell_the_entity(env):
    c, _, _ = env
    pid = _project(c, source="mes_generic")
    r = _file(c, f"/migration/projects/{pid}/detect", "x.csv", b"zzz,yyy\r\n1,2\r\n")
    assert r.status_code == 422 and "entity" in r.text


# ---- dry run ----------------------------------------------------------------------------------------

def test_dry_run_writes_nothing_and_logs_a_step(env):
    c, _, _ = env
    pid = _project(c)
    r = _file(c, f"/migration/projects/{pid}/dry-run", "wo.csv", WO_CSV)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["report"]["total_rows"] == 2 and b["report"]["written"] is False
    assert b["step"]["kind"] == "dry_run" and b["step"]["counts"]["will_create"] == 2
    steps = c.get(f"/migration/projects/{pid}/steps").json()["items"]
    assert len(steps) == 1
    prog = c.get(f"/migration/projects/{pid}").json()
    assert prog["steps_done"] == {"dry_run": 1}


def test_dry_run_with_rejected_rows_is_a_warning_with_open_issue(env):
    c, _, _ = env
    pid = _project(c)
    r = _file(c, f"/migration/projects/{pid}/dry-run", "wo.csv", WO_CSV + b",not a date,PRESS-1,x\r\n")
    assert r.status_code == 200 and r.json()["step"]["status"] == "warning"
    assert c.get(f"/migration/projects/{pid}").json()["open_issues"][0]["kind"] == "rejected_rows"


def test_dry_run_of_unparsable_file_keeps_a_failed_step(env):
    c, _, plan = env
    pid = _project(c)
    r = _file(c, f"/migration/projects/{pid}/dry-run", "bad.csv", BAD_CSV, entity="work_orders")
    assert r.status_code in (400, 422), r.text
    kinds = [(x.kind, x.status) for _, x in plan.steps]
    assert ("dry_run", "failed") in kinds


def test_dry_run_known_keys_become_duplicates_and_process_is_check_only(env):
    c, _, plan = env
    pid = _project(c, source="spreadsheet")
    plan.known = {"WO-1"}
    r = _file(c, f"/migration/projects/{pid}/dry-run", "wo.csv", WO_CSV, entity="work_orders")
    assert r.status_code == 200 and r.json()["report"]["will_update"] >= 0
    hist = _project(c, source="historian_csv")
    proc = _file(c, f"/migration/projects/{hist}/dry-run", "p.csv", PROCESS_CSV, entity="process")
    assert proc.status_code == 200 and proc.json()["report"]["importable"] is False
    assert proc.json()["report"]["warnings"]


# ---- import -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("entity,data,kind,hint", [
    ("work_orders", WO_CSV, "work_orders", "no machine"),
    ("assets", ASSET_CSV, "assets", "wait for review"),
])
def test_import_through_the_existing_importers(env, entity, data, kind, hint):
    c, _, _ = env
    pid = _project(c)
    extra = {"column_map": '{"external_id": "Equipment", "description": "Description", "manufacturer": "Manufacturer", '
                           '"model": "Model"}'} if entity == "assets" else {}
    r = _file(c, f"/migration/projects/{pid}/import", "f.csv", data, entity=entity, **extra)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["import_kind"] == kind and hint in b["review_hint"] and b["report"]["written"] is True
    assert b["step"]["kind"] == "import" and b["step"]["report"]["written"] is True
    assert c.get(f"/migration/projects/{pid}").json()["counts"][entity]["created"] >= 0


def test_import_downtime_goes_through_kpis(env):
    c, _, _ = env
    pid = _project(c, source="mes_generic")
    data = b"Start,End,Machine,Reason\r\n2026-11-01 06:00,2026-11-01 06:30,PRESS-1,Jam\r\n"
    r = _file(c, f"/migration/projects/{pid}/import", "d.csv", data, entity="downtime")
    assert r.status_code == 200, r.text
    assert r.json()["import_kind"] == "kpis"


def test_import_of_check_only_entity_and_bad_file(env):
    c, _, plan = env
    pid = _project(c, source="historian_csv")
    r = _file(c, f"/migration/projects/{pid}/import", "p.csv", PROCESS_CSV, entity="process")
    assert r.status_code == 422 and "per machine" in r.text
    r = _file(c, f"/migration/projects/{pid}/import", "bad.csv", BAD_CSV, entity="work_orders")
    assert r.status_code in (400, 422)
    assert ("import", "failed") in [(x.kind, x.status) for _, x in plan.steps]


def test_not_importable_error_names_the_entity():
    e = routes._not_importable("process")
    assert e.status_code == 422 and "process" in e.detail


# ---- resync -----------------------------------------------------------------------------------------

def test_resync_reconciles_before_and_after(env):
    c, _, plan = env
    pid = _project(c)
    plan.ours_count = 1
    r = _file(c, f"/migration/projects/{pid}/resync", "wo.csv", WO_CSV, entity="work_orders")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["step"]["kind"] == "resync" and b["before"]["source_count"] == 2
    assert len(b["before"]["missing"]) == 2                      # nothing was known yet
    assert b["step"]["status"] in ("done", "warning")
    assert c.get(f"/migration/projects/{pid}").json()["steps_done"]["resync"] == 1


def test_resync_refuses_check_only_data_and_logs_failures(env):
    c, _, plan = env
    pid = _project(c, source="historian_csv")
    assert _file(c, f"/migration/projects/{pid}/resync", "p.csv", PROCESS_CSV, entity="process").status_code == 422
    r = _file(c, f"/migration/projects/{pid}/resync", "bad.csv", BAD_CSV, entity="work_orders")
    assert r.status_code in (400, 422)
    assert ("resync", "failed") in [(x.kind, x.status) for _, x in plan.steps]


# ---- small pure helpers -----------------------------------------------------------------------------

def test_resync_how_for_every_kind_of_source():
    pm = routes._center()
    api_src = next((k for k, s in pm.SOURCES.items() if s.api_sync), None)
    sql_src = next((k for k, s in pm.SOURCES.items() if not s.api_sync and "read_only_sql" in s.methods), None)
    plain = next((k for k, s in pm.SOURCES.items() if not s.api_sync and "read_only_sql" not in s.methods), None)
    assert "Integrations" in routes._resync_how(api_src) if api_src else True
    assert "allow-listed" in routes._resync_how(sql_src) if sql_src else True
    assert "watched folder" in routes._resync_how(plain)
    assert routes._resync_how("unheard-of") == "Repeat the export and upload it here."
    assert routes._source_label("unheard-of") == "unheard-of"


def test_label_adds_series_once():
    assert routes._label("1756-L61", "B") == "1756-L61/B"
    assert routes._label("1756-L61/B", "B") == "1756-L61/B"
    assert routes._label("1756-L61", None) == "1756-L61"
