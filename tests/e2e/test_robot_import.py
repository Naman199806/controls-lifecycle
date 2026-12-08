"""E2E (brief 74): plant -> line -> robot cell -> upload FANUC summary + .LS program, ABB RAPID module,
alarm log CSV through POST /machines/{id}/ingest -> jobs succeed -> controller lands in the device list
-> GET /machines/{id}/robot shows programs, I/O count, controller and last alarms.

Uses the in-memory store stand-ins; the real document.machine_id/metadata path is covered by
packages/store/tests/test_documents_robots.py against Postgres.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture
def flow(monkeypatch, tmp_path):
    from datetime import datetime, timezone

    import store
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants
    from documents_fake import FakeDocuments
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)

    class RobotDocuments(FakeDocuments):
        """Adds the 0018 machine attachment to the shared in-memory documents fake."""
        tick = 0

        def attach_to_machine(self, s, document_id, machine_id, metadata):
            db.get(s, "machine", machine_id)
            row = next(r for r in self.rows.values() if r.id == document_id)
            RobotDocuments.tick += 1
            row.machine_id, row.metadata = str(machine_id), metadata
            row.created_at = datetime(2026, 12, 1, 0, RobotDocuments.tick, tzinfo=timezone.utc)

        def list_for_machine(self, s, machine_id, kinds=None, limit=200):
            db.get(s, "machine", machine_id)
            mine = [r for (t, _), r in self.rows.items()
                    if t == str(s.tenant_id) and getattr(r, "machine_id", None) == str(machine_id)]
            return sorted(mine, key=lambda r: r.created_at, reverse=True)

    monkeypatch.setattr(store, "documents", RobotDocuments())
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router)
    yield client
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def _upload(c, mid, fixture, name):
    r = c.post(f"/machines/{mid}/ingest", files={"file": (name, (FIXTURES / fixture).read_bytes())})
    assert r.status_code == 202, r.text
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "succeeded", job
    return job["result"]


def test_robot_cell_import_end_to_end(flow):
    c = flow
    pid = c.post("/plants", json={"name": "Plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 4"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Robot cell 4"}).json()["id"]

    assert _upload(c, mid, "robot_fanuc_summary.dg", "SUMMARY.DG")["devices_upserted"] == 3
    assert _upload(c, mid, "robot_fanuc_pick.ls", "PICK_PART.LS")["document_kind"] == "fanuc_ls"
    assert _upload(c, mid, "robot_abb_main.mod", "MainModule.mod")["document_kind"] == "abb_rapid"
    res = _upload(c, mid, "robot_alarms_fanuc.csv", "alarm_history.csv")
    assert res["document_kind"] == "robot_alarm_csv" and res["warnings"]

    devices = c.get(f"/machines/{mid}/devices").json()["items"]
    ctl = next(d for d in devices if d["device"]["is_controller"])
    assert ctl["device"]["vendor"] == "FANUC" and ctl["device"]["firmware"] == "V9.30P/18"

    robot = c.get(f"/machines/{mid}/robot").json()
    assert robot["controllers"][0]["controller_model"] == "R-30iB Plus"
    assert {p["name"] for p in robot["programs"]} >= {"PICK_PART", "main", "PickPart"}
    assert robot["io_count"] == 11
    assert robot["alarm_count"] == 4 and robot["last_alarms"][0]["code"] == "SRVO-062"
    assert len(robot["documents"]) == 4


def test_bad_robot_file_reports_code(flow):
    c = flow
    pid = c.post("/plants", json={"name": "P"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "R"}).json()["id"]
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("PICK.TP.ls", b"\x00\x01binary")})
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "failed" and job["error"]["code"] == "PARSER_ROBOT_INVALID"
    assert c.get(f"/machines/{mid}/robot").json()["documents"] == []
