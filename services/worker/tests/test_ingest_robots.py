"""ingest_into_machine with robot exports (brief 74): FANUC .LS/.DG, ABB RAPID/system XML, alarm CSV."""
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
import store
import store.documents  # noqa: F401

from conftest import PARSER_FIXTURES, TENANT
from jobqueue.client import get_status, submit
from worker import jobs

MACHINE = "00000000-0000-0000-0000-00000000000d"
USER = "00000000-0000-0000-0000-00000000aaaa"


@pytest.fixture
def fake_store(monkeypatch):
    calls = {"docs": [], "devices": [], "attached": []}

    @contextmanager
    def fake_session(engine, tenant_id, user_id):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

    class Devices:
        def upsert_from_ingest(self, s, machine_id, document_id, devices, *, source=None):
            calls["devices"].append(list(devices))
            return [object() for _ in devices]

    class Documents:
        def create(self, s, kind, filename, sha256, size_bytes, storage_ref, uploaded_by=None):
            row = SimpleNamespace(id=uuid.uuid4(), kind=kind, filename=filename)
            calls["docs"].append(row)
            return row

        def attach_to_machine(self, s, document_id, machine_id, metadata):
            calls["attached"].append((document_id, str(machine_id), metadata))

    monkeypatch.setattr(jobs, "_store_engine", lambda: object())
    monkeypatch.setattr(store, "tenant_session", fake_session)
    monkeypatch.setattr(store, "devices", Devices())
    monkeypatch.setattr(store, "documents", Documents())
    return calls


def run(put_doc, fixture, filename=None):
    filename = filename or fixture
    ref = put_doc(filename, (PARSER_FIXTURES / fixture).read_bytes())
    jid = submit("ingest_into_machine", {"document_ref": ref, "filename": filename, "machine_id": MACHINE,
                                         "user_id": USER}, request_id="req-1", tenant_id=TENANT)
    return get_status(jid, TENANT)


def test_fanuc_program_attached_with_summary(put_doc, fake_store):
    s = run(put_doc, "robot_fanuc_pick.ls", "PICK_PART.LS")
    assert s.state == "succeeded", s.error
    (doc,) = fake_store["docs"]
    assert doc.kind == "fanuc_ls"
    (doc_id, machine, meta), = fake_store["attached"]
    assert doc_id == doc.id and machine == MACHINE
    assert meta["kind"] == "fanuc_ls" and meta["programs"][0]["name"] == "PICK_PART" and meta["io_count"] == 5
    assert s.result["devices_upserted"] == 0 and s.result["document_kind"] == "fanuc_ls"


def test_fanuc_summary_creates_controller_devices(put_doc, fake_store):
    s = run(put_doc, "robot_fanuc_summary.dg", "SUMMARY.DG")
    assert s.state == "succeeded", s.error
    (devs,) = fake_store["devices"]
    assert devs[0].is_controller and devs[0].vendor == "FANUC" and len(devs) == 3
    assert s.result["devices_upserted"] == 3
    assert fake_store["attached"][0][2]["controller_model"] == "R-30iB Plus"


@pytest.mark.parametrize("fixture,filename", [("robot_abb_main.mod", "MainModule.mod"),
                                              ("robot_abb_main.mod", "BASE.SYS"),
                                              ("robot_abb_system.xml", "system.xml")])
def test_abb_files(put_doc, fake_store, fixture, filename):
    s = run(put_doc, fixture, filename)
    assert s.state == "succeeded", s.error
    assert fake_store["docs"][0].kind == "abb_rapid"
    assert fake_store["attached"][0][2]["vendor"] == "ABB"


def test_alarm_csv_detected_and_attached(put_doc, fake_store):
    s = run(put_doc, "robot_alarms_fanuc.csv", "alarm_history.csv")
    assert s.state == "succeeded", s.error
    assert fake_store["docs"][0].kind == "robot_alarm_csv"
    meta = fake_store["attached"][0][2]
    assert meta["alarm_count"] == 4 and meta["alarms"][0]["code"] == "SRVO-062"
    assert s.result["devices_upserted"] == 0


def test_gx_csv_still_routes_to_gx(put_doc, fake_store):
    s = run(put_doc, "gx_iqr_utf8.csv")
    assert s.state == "succeeded", s.error
    assert fake_store["docs"][0].kind == "gxworks_csv"
    assert fake_store["attached"] == []


def test_bad_robot_file_fails_with_parser_code(put_doc, fake_store):
    ref = put_doc("bad.ls", b"not a program\n")
    jid = submit("ingest_into_machine", {"document_ref": ref, "filename": "bad.ls", "machine_id": MACHINE,
                                         "user_id": USER}, request_id="r", tenant_id=TENANT)
    s = get_status(jid, TENANT)
    assert s.state == "failed" and s.error.code == "PARSER_ROBOT_INVALID"
    assert fake_store["docs"] == []


def test_plain_ingest_file_parses_robot_program(put_doc):
    ref = put_doc("p.ls", (PARSER_FIXTURES / "robot_fanuc_pick.ls").read_bytes())
    jid = submit("ingest_file", {"document_ref": ref, "filename": "p.ls"}, request_id="r", tenant_id=TENANT)
    s = get_status(jid, TENANT)
    assert s.state == "succeeded", s.error
    assert s.result["document_kind"] == "fanuc_ls" and s.result["devices"] == []
