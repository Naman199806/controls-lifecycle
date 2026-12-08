"""GET /machines/{id}/robot: the robot section of the machine page (brief 74), built from attached documents."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import store

from api.routes import machine_ingest
from api.routes import machines as machines_routes
from api.routes import plants as plants_routes
from parser.robots import parse_robot_file
from v3_harness import ALL_SCOPES, TENANT_B, USER_B, install_fake_store, make_client, principal

from pathlib import Path

FIX = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


class FakeDocuments:
    def __init__(self, db):
        self.db, self.rows = db, {}

    def add(self, machine_id, filename, n):
        r = parse_robot_file(filename, (FIX / filename).read_bytes())
        self.rows.setdefault(machine_id, []).append(SimpleNamespace(
            id=uuid4(), kind=r.document_kind, filename=filename, created_at=T0 + timedelta(minutes=n),
            metadata=r.metadata()))

    def list_for_machine(self, s, machine_id, kinds=None, limit=200):
        self.db.get(s, "machine", machine_id)  # 404 for a missing or other-tenant machine
        return sorted(self.rows.get(str(machine_id), []), key=lambda d: d.created_at, reverse=True)


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    docs = FakeDocuments(db)
    monkeypatch.setattr(store, "documents", docs)
    client, who = make_client(plants_routes.router, machines_routes.router, machine_ingest.router)
    pid = client.post("/plants", json={"name": "P"}).json()["id"]
    lid = client.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
    mid = client.post(f"/lines/{lid}/machines", json={"name": "Robot cell"}).json()["id"]
    return SimpleNamespace(client=client, who=who, mid=mid, docs=docs)


def test_empty_machine(api):
    r = api.client.get(f"/machines/{api.mid}/robot")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["programs"] == [] and body["controllers"] == [] and body["io_count"] == 0
    assert body["last_alarms"] == [] and body["alarm_count"] == 0 and body["documents"] == []


def test_section_merges_programs_controller_and_alarms(api):
    for n, f in enumerate(["robot_fanuc_summary.dg", "robot_fanuc_pick.ls", "robot_abb_main.mod",
                           "robot_alarms_fanuc.csv", "robot_alarms_abb.csv"]):
        api.docs.add(api.mid, f, n)
    body = api.client.get(f"/machines/{api.mid}/robot").json()
    (ctl,) = body["controllers"]
    assert ctl == {"vendor": "FANUC", "robot_name": "CELL4_R1", "controller_model": "R-30iB Plus",
                   "robot_model": "R-2000iC/165F", "software_version": "V9.30P/18",
                   "file": "robot_fanuc_summary.dg"}
    names = [(p["vendor"], p["name"]) for p in body["programs"]]
    assert names == [("ABB", "CalcOffset"), ("ABB", "main"), ("ABB", "PickPart"), ("ABB", "PlacePart"),
                     ("ABB", "trStop"), ("FANUC", "PICK_PART")]
    pick = next(p for p in body["programs"] if p["name"] == "PICK_PART")
    assert pick["io_count"] == 5 and pick["calls"] == ["CHECK_PART", "HEARTBEAT", "PLACE_PART"]
    assert body["io_count"] == 11
    assert body["missing_routines"] == ["CHECK_PART", "HEARTBEAT", "LogCycle", "PLACE_PART"]
    assert body["tools"] == ["tGripper"] and body["work_objects"] == ["wobjConveyor"]
    assert body["alarm_count"] == 7
    assert [a["code"] for a in body["last_alarms"][:2]] == ["10010", "10012"]
    assert body["alarms_by_severity"] == {"fault": 4, "warning": 2, "info": 1}
    assert len(body["documents"]) == 5 and body["documents"][0]["filename"] == "robot_alarms_abb.csv"


def test_newer_upload_of_same_program_wins_and_alarms_dedupe(api):
    api.docs.add(api.mid, "robot_fanuc_pick.ls", 0)
    api.docs.add(api.mid, "robot_fanuc_pick.ls", 5)
    api.docs.add(api.mid, "robot_alarms_fanuc.csv", 1)
    api.docs.add(api.mid, "robot_alarms_fanuc.csv", 6)
    body = api.client.get(f"/machines/{api.mid}/robot").json()
    assert len(body["programs"]) == 1 and body["alarm_count"] == 4


def test_last_alarms_capped(api, monkeypatch):
    monkeypatch.setattr(machine_ingest, "LAST_ALARMS", 2)
    api.docs.add(api.mid, "robot_alarms_fanuc.csv", 0)
    assert len(api.client.get(f"/machines/{api.mid}/robot").json()["last_alarms"]) == 2


def test_other_tenant_404(api):
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    assert api.client.get(f"/machines/{api.mid}/robot").status_code == 404



@pytest.mark.parametrize("name", ["PICK_PART.LS", "SUMMARY.DG", "MainModule.mod", "USER.sys", "alarms.csv"])
def test_robot_exports_upload_through_machine_ingest(monkeypatch, tmp_path, name):
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps as worker_deps

    install_fake_store(monkeypatch)
    sent = []
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    worker_deps.configure(documents=LocalDocumentStore(tmp_path))
    try:
        client, _ = make_client(plants_routes.router, machines_routes.router, machine_ingest.router)
        pid = client.post("/plants", json={"name": "P"}).json()["id"]
        lid = client.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
        mid = client.post(f"/lines/{lid}/machines", json={"name": "R"}).json()["id"]
        r = client.post(f"/machines/{mid}/ingest", files={"file": (name, b"/PROG X\n")})
        assert r.status_code == 202, r.text
        (kind, kw), = sent
        assert kind == "ingest_into_machine" and kw["filename"] == name
        assert kw["document_ref"].endswith(name.rsplit(".", 1)[1].lower())
    finally:
        worker_deps.configure()
        set_store(None)
        set_dispatcher(None)
