from contextlib import contextmanager
from types import SimpleNamespace

import pytest
import store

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

    monkeypatch.setattr(jobs, "_store_engine", lambda: object())
    monkeypatch.setattr(store, "tenant_session", fake_session)
    monkeypatch.setattr(store, "devices", Devices())
    return calls


def run(params):
    jid = submit("ingest_into_machine", params, request_id="req-1", tenant_id=TENANT)
    return get_status(jid, TENANT)


def test_ingest_into_machine_upserts_devices(put_doc, fake_store):
    ref = put_doc("c.L5X", (PARSER_FIXTURES / "sample_controller.L5X").read_bytes())
    s = run({"document_ref": ref, "filename": "c.L5X", "machine_id": MACHINE, "user_id": USER})
    assert s.state == "succeeded", s.error
    assert s.result["devices_upserted"] == 5 and s.result["document_id"] is None
    (call,) = fake_store
    assert call["source"] == "c.L5X" and str(call["machine_id"]) == MACHINE
    assert call["session"].tenant_id == TENANT and call["session"].user_id == USER
    assert len(call["devices"]) == 5


def test_ingest_into_machine_unsupported_type(put_doc, fake_store):
    ref = put_doc("x.bin", b"1")
    s = run({"document_ref": ref, "filename": "x.bin", "machine_id": MACHINE, "user_id": USER})
    assert s.error.code == "WORKER_UNSUPPORTED_FILE_TYPE"
    assert fake_store == []
