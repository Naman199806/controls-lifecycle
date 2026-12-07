from types import SimpleNamespace

import pytest
from jobqueue import set_dispatcher
from jobqueue.documents import LocalDocumentStore
from jobqueue.status import MemoryJobStore, set_store
from worker import deps as worker_deps

from api.routes import machine_ingest
from api.routes import machines as machines_routes
from api.routes import plants as plants_routes
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

MISSING = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def api(monkeypatch, tmp_path):
    install_fake_store(monkeypatch)
    sent = []
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    worker_deps.configure(documents=LocalDocumentStore(tmp_path))
    client, who = make_client(plants_routes.router, machines_routes.router, machine_ingest.router)
    pid = client.post("/plants", json={"name": "P"}).json()["id"]
    lid = client.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
    mid = client.post(f"/lines/{lid}/machines", json={"name": "M"}).json()["id"]
    yield SimpleNamespace(client=client, who=who, mid=mid, sent=sent)
    worker_deps.configure()
    set_store(None)
    set_dispatcher(None)


def test_ingest_into_machine_queues_job(api):
    r = api.client.post(f"/machines/{api.mid}/ingest", files={"file": ("c.L5X", b"<RSLogix5000Content/>")})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["state"] == "queued" and body["job_id"]
    (kind, kw), = api.sent
    assert kind == "ingest_into_machine"
    assert kw["machine_id"] == api.mid and kw["user_id"] == USER_A and kw["tenant_id"] == TENANT_A
    assert kw["filename"] == "c.L5X" and kw["document_ref"].endswith(".l5x")


def test_ingest_missing_machine_404(api):
    r = api.client.post(f"/machines/{MISSING}/ingest", files={"file": ("c.L5X", b"x")})
    assert r.status_code == 404 and api.sent == []


def test_ingest_other_tenant_machine_404(api):
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    r = api.client.post(f"/machines/{api.mid}/ingest", files={"file": ("c.L5X", b"x")})
    assert r.status_code == 404 and api.sent == []
