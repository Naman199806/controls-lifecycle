import hashlib
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
import store
import store.documents  # noqa: F401  (submodule; not yet re-exported by store/__init__)

from conftest import PARSER_FIXTURES, TENANT
from jobqueue.client import get_status, submit
from worker import jobs

MACHINE = "00000000-0000-0000-0000-00000000000d"
USER = "00000000-0000-0000-0000-00000000aaaa"


@pytest.fixture
def fake_store(monkeypatch):
    calls = []

    @contextmanager
    def fake_session(engine, tenant_id, user_id):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

    class Devices:
        def upsert_from_ingest(self, s, machine_id, document_id, devices, *, source=None):
            calls.append(dict(session=s, machine_id=machine_id, document_id=document_id,
                              devices=list(devices), source=source))
            return [object() for _ in devices]

    class Documents:
        def __init__(self):
            self.by_sha = {}

        def create(self, s, kind, filename, sha256, size_bytes, storage_ref, uploaded_by=None):
            row = self.by_sha.setdefault((s.tenant_id, sha256), SimpleNamespace(
                id=uuid.uuid4(), kind=kind, filename=filename, sha256=sha256, size_bytes=size_bytes,
                storage_ref=storage_ref, uploaded_by=uploaded_by))
            calls.append(dict(document=row))
            return row

    monkeypatch.setattr(jobs, "_store_engine", lambda: object())
    monkeypatch.setattr(store, "tenant_session", fake_session)
    monkeypatch.setattr(store, "devices", Devices())
    monkeypatch.setattr(store, "documents", Documents())
    return calls


def run(params):
    jid = submit("ingest_into_machine", params, request_id="req-1", tenant_id=TENANT)
    return get_status(jid, TENANT)


def test_ingest_into_machine_creates_document_and_links_devices(put_doc, fake_store):
    data = (PARSER_FIXTURES / "sample_controller.L5X").read_bytes()
    ref = put_doc("c.L5X", data)
    s = run({"document_ref": ref, "filename": "c.L5X", "machine_id": MACHINE, "user_id": USER})
    assert s.state == "succeeded", s.error
    doc_call, dev_call = fake_store
    doc = doc_call["document"]
    assert (doc.kind, doc.filename, doc.size_bytes) == ("l5x", "c.L5X", len(data))
    assert doc.sha256 == hashlib.sha256(data).hexdigest()
    assert doc.storage_ref == f"{TENANT}/{ref}" and doc.uploaded_by == USER
    assert s.result["devices_upserted"] == 5 and s.result["document_id"] == str(doc.id)
    assert dev_call["document_id"] == doc.id and dev_call["source"] is None
    assert str(dev_call["machine_id"]) == MACHINE
    assert dev_call["session"].tenant_id == TENANT and dev_call["session"].user_id == USER
    assert len(dev_call["devices"]) == 5


def test_same_file_twice_reuses_document(put_doc, fake_store):
    data = (PARSER_FIXTURES / "sample_controller.L5X").read_bytes()
    first = run({"document_ref": put_doc("a.L5X", data), "filename": "a.L5X", "machine_id": MACHINE,
                 "user_id": USER})
    again = run({"document_ref": put_doc("b.L5X", data), "filename": "b.L5X", "machine_id": MACHINE,
                 "user_id": USER})
    assert first.result["document_id"] == again.result["document_id"]


def test_ingest_into_machine_unsupported_type(put_doc, fake_store):
    ref = put_doc("x.bin", b"1")
    s = run({"document_ref": ref, "filename": "x.bin", "machine_id": MACHINE, "user_id": USER})
    assert s.error.code == "WORKER_UNSUPPORTED_FILE_TYPE"
    assert fake_store == []
