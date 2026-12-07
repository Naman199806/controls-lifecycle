import pytest

from jobqueue import (DocumentNotFound, LocalDocumentStore, MemoryJobStore, get_status, set_dispatcher,
                      set_store, submit)


@pytest.fixture(autouse=True)
def memory_store():
    set_store(MemoryJobStore())
    yield
    set_store(None)
    set_dispatcher(None)


def test_submit_dispatches_by_kind_with_context():
    sent = []
    set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    jid = submit("ingest_file", {"document_ref": "d1", "filename": "a.L5X"}, request_id="r1", tenant_id="t1")
    assert sent == [("ingest_file", {"document_ref": "d1", "filename": "a.L5X",
                                     "request_id": "r1", "tenant_id": "t1", "job_id": jid})]
    assert get_status(jid, "t1").state == "queued"


def test_other_tenant_cannot_see_job():
    set_dispatcher(lambda kind, kw: None)
    jid = submit("ingest_file", {}, request_id="r", tenant_id="t1")
    assert get_status(jid, "t2") is None


def test_idempotency_returns_same_job():
    set_dispatcher(lambda kind, kw: None)
    a = submit("ingest_file", {}, request_id="r1", tenant_id="t", idempotency_key="k")
    b = submit("ingest_file", {}, request_id="r2", tenant_id="t", idempotency_key="k")
    assert a == b


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        submit("format_disk", {}, request_id="r", tenant_id="t")


def test_local_documents_roundtrip_and_tenant_jail(tmp_path):
    store = LocalDocumentStore(tmp_path)
    store.put("doc.L5X", "t1", b"<x/>")
    assert store.get("doc.L5X", "t1") == b"<x/>"
    with pytest.raises(DocumentNotFound):
        store.get("doc.L5X", "t2")
    with pytest.raises(DocumentNotFound):
        store.put("../t2/evil", "t1", b"x")
