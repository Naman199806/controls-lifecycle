"""Migration center repository (brief 105) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import time
import uuid

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import migrations_plan as mp
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def plant_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Mig plant {tag}")
    return p, lines.create(s, p.id, f"Filler line {tag}")


def project(s, **kw):
    p, ln = plant_line(s)
    d = dict(name="Maximo to Racklore, line 1", source="maximo", scope="line", plant_id=p.id, line_id=ln.id)
    d.update(kw)
    return mp.create_project(s, **d)


def test_create_get_list_projects(a):
    with a() as s:
        pr = project(s)
        assert (pr.phase, pr.scope, pr.source, pr.cutover) == ("discover", "line", "maximo", {})
        assert pr.created_by is not None
        assert mp.get_project(s, pr.id) == pr
        time.sleep(0.003)
        pr2 = project(s, scope="plant", line_id=None, source="sap_pm")
        page = mp.list_projects(s, limit=1)
        assert [x.id for x in page.items] == [pr2.id] and page.next_cursor           # newest first
        assert mp.list_projects(s, cursor=page.next_cursor, limit=50).items[0].id == pr.id
        with pytest.raises(StoreNotFound):
            mp.get_project(s, uuid.uuid4())


def test_project_scope_rules(a):
    with a() as s:
        p, ln = plant_line(s)
        other, _ = plant_line(s)
        with pytest.raises(StoreInvalidInput):
            mp.create_project(s, name="x", source="maximo", scope="line", plant_id=p.id, line_id=None)
        with pytest.raises(StoreInvalidInput):
            mp.create_project(s, name="x", source="maximo", scope="line", plant_id=other.id, line_id=ln.id)
        with pytest.raises(StoreInvalidInput):
            mp.create_project(s, name="x", source="Bad Source!", scope="plant", plant_id=p.id)
        with pytest.raises(StoreInvalidInput):
            mp.create_project(s, name="", source="maximo", scope="plant", plant_id=p.id)
        with pytest.raises(StoreInvalidInput):
            mp.create_project(s, name="x", source="maximo", scope="site", plant_id=p.id)


def test_steps_are_recorded_and_listed(a):
    with a() as s:
        pr = project(s)
        st = mp.record_step(s, pr.id, "dry_run", status="warning", entity="assets", filename="assets.csv",
                            counts={"total_rows": 5, "rejected": 1}, report={"rejected": [{"row": 6, "reason": "x"}]})
        assert (st.kind, st.status, st.counts["rejected"], st.report["rejected"][0]["row"]) == ("dry_run", "warning", 1, 6)
        with pytest.raises(StoreInvalidInput):
            mp.record_step(s, pr.id, "explode", status="done")
        with pytest.raises(StoreInvalidInput):
            mp.record_step(s, pr.id, "import", status="maybe")
        with pytest.raises(StoreNotFound):
            mp.record_step(s, uuid.uuid4(), "import", status="done")
        assert [x.id for x in mp.list_steps(s, pr.id).items] == [st.id]


def test_phase_walk_needs_an_import_before_parallel_run(a):
    with a() as s:
        pr = project(s)
        with pytest.raises(StoreInvalidTransition):
            mp.set_phase(s, pr.id, "parallel_run")          # skips line_pilot
        assert mp.set_phase(s, pr.id, "line_pilot").phase == "line_pilot"
        with pytest.raises(StoreInvalidTransition):
            mp.set_phase(s, pr.id, "parallel_run")          # nothing imported yet
        mp.record_step(s, pr.id, "import", status="done", entity="assets", counts={"created": 3})
        assert mp.set_phase(s, pr.id, "parallel_run").phase == "parallel_run"
        assert mp.set_phase(s, pr.id, "line_pilot").phase == "line_pilot"          # going back is fine
        with pytest.raises(StoreInvalidInput):
            mp.set_phase(s, pr.id, "done")
        kinds = [x.kind for x in mp.list_steps(s, pr.id).items]
        assert kinds.count("phase") == 3


def test_cutover_checklist_and_sign_off(a, tenants):
    with a() as s:
        pr = project(s)
        got = mp.set_cutover(s, pr.id, {"move_first": ["troubleshooting", "shift_report"],
                                        "stays_in_source": ["work_order_execution"], "notes": "PM stays in Maximo"},
                             sign_off=False)
        assert got.cutover["move_first"] == ["troubleshooting", "shift_report"]
        assert "signed_off_by" not in got.cutover
        signed = mp.set_cutover(s, pr.id, got.cutover, sign_off=True)
        assert signed.cutover["signed_off_by"] == str(tenants[0].user_id) and signed.cutover["signed_off_at"]
        with pytest.raises(StoreInvalidInput):
            mp.set_cutover(s, pr.id, {"move_first": ["launch_rockets"]}, sign_off=False)


def test_progress_counts_and_open_issues(a):
    with a() as s:
        pr = project(s)
        mp.record_step(s, pr.id, "dry_run", status="warning", entity="assets",
                       counts={"total_rows": 5, "valid_rows": 4, "rejected": 1, "duplicates": 2, "unmatched": 0})
        mp.record_step(s, pr.id, "import", status="done", entity="assets",
                       counts={"total_rows": 5, "valid_rows": 4, "rejected": 1, "created": 3, "updated": 0})
        mp.record_step(s, pr.id, "resync", status="warning", entity="downtime",
                       counts={"total_rows": 4, "valid_rows": 3, "rejected": 1, "unmatched": 1, "missing": 0,
                               "created": 3})
        prog = mp.progress(s, pr.id)
        assert prog.project.id == pr.id
        assert prog.steps_done == {"dry_run": 1, "import": 1, "resync": 1}
        assert prog.counts == {"assets": {"total_rows": 5, "valid_rows": 4, "rejected": 1, "created": 3, "updated": 0},
                               "downtime": {"total_rows": 4, "valid_rows": 3, "rejected": 1, "unmatched": 1,
                                            "missing": 0, "created": 3}}
        issues = {(i["entity"], i["kind"]): i["count"] for i in prog.open_issues}
        assert issues == {("assets", "rejected_rows"): 1, ("downtime", "rejected_rows"): 1,
                          ("downtime", "unmatched_machines"): 1}


def test_templates_upsert_per_tenant(a, b):
    with a() as s:
        t1 = mp.save_template(s, "upkeep", "assets", {"external_id": "Asset ID", "description": "Asset Name"})
        assert t1.version == 1
        t2 = mp.save_template(s, "upkeep", "assets", {"external_id": "Asset ID", "description": "Name"})
        assert (t2.id, t2.version, t2.column_map["description"]) == (t1.id, 2, "Name")
        assert mp.get_template(s, "upkeep", "assets").version == 2
        assert mp.get_template(s, "upkeep", "work_orders") is None
        assert [t.source for t in mp.list_templates(s, source="upkeep")] == ["upkeep"]
        with pytest.raises(StoreInvalidInput):
            mp.save_template(s, "upkeep", "assets", {"external_id": 7})
        with pytest.raises(StoreInvalidInput):
            mp.save_template(s, "upkeep", "assets", {f"f{i}": "h" for i in range(200)})
    with b() as s:
        assert mp.get_template(s, "upkeep", "assets") is None
        mine = mp.save_template(s, "upkeep", "assets", {"external_id": "Code"})
        assert mine.version == 1


def test_rls_isolates_projects_and_steps(a, b, engine):
    with a() as s:
        pr = project(s)
        mp.record_step(s, pr.id, "import", status="done", entity="assets")
    with b() as s:
        with pytest.raises(StoreNotFound):
            mp.get_project(s, pr.id)
        assert all(x.id != pr.id for x in mp.list_projects(s, limit=200).items)
        with pytest.raises(StoreNotFound):
            mp.record_step(s, pr.id, "import", status="done")
        assert s.conn.execute(text("select count(*) from migration_step where project_id = :p"), {"p": pr.id}).scalar() == 0
        bp, _ = plant_line(s)
        with pytest.raises(StoreNotFound):          # a's plant is invisible to b
            mp.create_project(s, name="x", source="maximo", scope="plant", plant_id=pr.plant_id)
        assert mp.create_project(s, name="b", source="maximo", scope="plant", plant_id=bp.id).plant_id == bp.id


def test_existing_data_for_dry_runs(a):
    with a() as s:
        p, ln = plant_line(s)
        m = machines.create(s, ln.id, "Filler PLC cell")
        s.conn.execute(text("update machine set external_id = 'FL1-FILL', source_format = 'maximo', "
                       "serial_number = 'SN-1' where id = :id"), {"id": m.id})
        got = {x.id: x for x in mp.existing_machines(s)}
        assert got[m.id].external_id == "FL1-FILL" and got[m.id].serial == "SN-1"
        assert got[m.id].plant_id == p.id and got[m.id].line_id == ln.id
        assert (ln.id, ln.name) in mp.existing_lines(s)
        assert mp.known_keys(s, "assets", "maximo", ["FL1-FILL", "NOPE"]) == {"FL1-FILL"}
        assert mp.known_keys(s, "assets", "fiix", ["FL1-FILL"]) == set()
        assert mp.known_keys(s, "work_orders", "maximo", []) == set()
        assert mp.known_keys(s, "downtime", "generic", ["x|y|z"]) == set()
        assert mp.count_ours(s, "assets", "maximo") >= 1
        assert mp.count_ours(s, "downtime", "generic") is None
        with pytest.raises(StoreInvalidInput):
            mp.known_keys(s, "devices", "generic", ["x"])
