"""Manual routes (brief 66) on in-memory stores: upload -> job, list rows, page text, confirm, reject.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app, and
add the job kind to jobqueue KINDS / worker.local.TASKS the way the integration notes ask.
"""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import store

from api.routes import manuals
from manuals_fake import install_fake_manuals
from v3_harness import ALL_SCOPES, TENANT_B, USER_B, FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "documents"))
from manual_pdfs import servo_press_manual  # noqa: E402

SCOPES = ALL_SCOPES | {"review:read", "review:write", "jobs:read"}
QUOTE = "2            1756-IB16                        Digital input module 16 pt                  2          Rockwell"


@pytest.fixture
def env(monkeypatch):
    import jobqueue.client

    db = install_fake_store(monkeypatch)
    fake = install_fake_manuals(monkeypatch, machine_ok=lambda s, mid: store.machines.get(s, mid))
    sent = []
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, manuals.JOB_KIND))
    from jobqueue import set_dispatcher
    from jobqueue.status import MemoryJobStore, set_store
    from jobqueue.documents import configure_documents
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    client, who = make_client(manuals.router)
    who.current = principal(scopes=SCOPES)
    machine = db.insert(FakeSession(TENANT_A, USER_A), "machine", line_id=uuid4(), name="SP-200",
                        criticality=3, downtime_cost_per_hour=None)
    yield client, who, fake, machine, sent
    set_dispatcher(None)
    set_store(None)
    configure_documents(None)


@pytest.fixture(autouse=True)
def docs_dir(tmp_path, monkeypatch):
    from jobqueue.documents import LocalDocumentStore, configure_documents
    (tmp_path / TENANT_A).mkdir()
    configure_documents(LocalDocumentStore(tmp_path))
    yield tmp_path


def seed(fake, machine, *, pn="1756-IB16", quote=QUOTE, origin="rule", manufacturer="Rockwell Automation",
         page=2, line=4, tenant=TENANT_A, machine_id=None, doc=None):
    from store import EvidenceIn
    s = FakeSession(tenant, USER_A)
    doc = doc or fake.doc_create(s, "manual", "sp200.pdf", uuid4().hex * 2, 10, "ref.pdf")
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(pn)
    return fake.propose(s, source_kind="manual_pdf", target_table="machine_spare_part", source_document_id=doc.id,
                        payload={"machine_id": str(machine_id or machine.id), "origin": origin, "part_number": pn,
                                 "catalog_number": base, "series": series, "description": "Input module",
                                 "quantity": 2, "manufacturer": manufacturer, "page": page, "line": line},
                        confidence=0.95 if origin == "rule" else 0.7, model=None if origin == "rule" else "fake-1",
                        evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": page, "line": line},
                                             quote)])


def upload(client, machine_id, data, name="sp200.pdf"):
    return client.post(f"/machines/{machine_id}/manuals", files={"file": (name, data, "application/pdf")})


# ---- upload -------------------------------------------------------------------------------

def test_upload_pdf_queues_a_job(env):
    client, _, _, machine, sent = env
    r = upload(client, machine.id, servo_press_manual())
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "queued"
    (kind, kw), = sent
    assert kind == "extract_manual_parts" and kw["machine_id"] == str(machine.id)
    assert kw["filename"] == "sp200.pdf" and kw["document_ref"].endswith(".pdf") and kw["user_id"] == USER_A


@pytest.mark.parametrize("name,data", [("manual.docx", b"PK\x03\x04"), ("manual.pdf", b"<html>not pdf</html>"),
                                       ("manual.txt", b"%PDF-1.7")])
def test_upload_refuses_anything_but_pdf(env, name, data):
    client, _, _, machine, sent = env
    r = upload(client, machine.id, data, name)
    assert r.status_code == 415 and sent == []


def test_upload_size_cap(env, monkeypatch):
    client, _, _, machine, sent = env
    monkeypatch.setattr(manuals, "MANUAL_MAX_BYTES", 1000)
    r = upload(client, machine.id, servo_press_manual())
    assert r.status_code == 413 and sent == []


def test_upload_to_other_tenants_machine_is_404(env):
    client, who, _, machine, sent = env
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert upload(client, machine.id, servo_press_manual()).status_code == 404 and sent == []


# ---- list ---------------------------------------------------------------------------------

def test_lists_rows_with_trust_labels_page_and_quote(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine)
    doc = fake.doc_get(FakeSession(TENANT_A, USER_A), x.source_document_id)
    seed(fake, machine, pn="BLT-5521-A", origin="ai", manufacturer=None, page=4, line=2, doc=doc,
         quote="Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours.")
    r = client.get(f"/machines/{machine.id}/manual-parts")
    assert r.status_code == 200, r.text
    rule, ai = r.json()["items"]
    assert (rule["origin"], rule["label"], rule["page"], rule["line"]) == (
        "rule", "Read from parts table · needs review", 2, 4)
    assert rule["quote"] == QUOTE and rule["manufacturer"] == "Rockwell Automation"
    assert (ai["origin"], ai["label"], ai["model"]) == ("ai", "AI suggestion · needs review", "fake-1")
    assert not any("compatible" in str(v).lower() for v in (*rule.values(), *ai.values()))
    assert client.get(f"/machines/{machine.id}/manual-parts", params={"status": "confirmed"}).json()["items"] == []
    assert client.get(f"/machines/{machine.id}/manual-parts", params={"status": "maybe"}).status_code == 422


def test_list_manuals_with_counts(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine)
    seed(fake, machine, pn="LS-4471", quote="6  LS-4471  Limit switch  2", doc=fake.doc_get(
        FakeSession(TENANT_A, USER_A), x.source_document_id))
    (m,) = client.get(f"/machines/{machine.id}/manuals").json()["items"]
    assert (m["filename"], m["proposed"], m["confirmed"]) == ("sp200.pdf", 2, 0)


def test_other_tenant_cannot_list(env):
    client, who, fake, machine, _ = env
    seed(fake, machine)
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/machines/{machine.id}/manual-parts").status_code == 404


# ---- confirm / reject ---------------------------------------------------------------------

def test_confirm_adds_the_catalog_part_with_full_manufacturer(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine)
    r = client.post(f"/machines/{machine.id}/manual-parts/{x.id}/confirm", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "confirmed" and body["manufacturer"] == "Rockwell Automation"
    assert UUID(body["catalog_part_id"]) == fake.parts[("Rockwell Automation", "1756-IB16", None)]
    listed = client.get(f"/machines/{machine.id}/manual-parts", params={"status": "confirmed"}).json()["items"]
    assert [i["catalog_number"] for i in listed] == ["1756-IB16"]
    again = client.post(f"/machines/{machine.id}/manual-parts/{x.id}/confirm", json={})
    assert again.status_code == 409 and again.json()["error"]["code"] == "STORE_INVALID_TRANSITION"


def test_confirm_needs_a_manufacturer_when_the_manual_names_none(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine, pn="BLT-5521-A", origin="ai", manufacturer=None,
             quote="Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours.")
    url = f"/machines/{machine.id}/manual-parts/{x.id}/confirm"
    assert client.post(url, json={}).status_code == 422
    r = client.post(url, json={"manufacturer": "allen bradley"})
    assert r.status_code == 200 and r.json()["manufacturer"] == "Rockwell Automation"
    assert r.json()["label"] == "AI suggestion · needs review"


def test_confirm_refuses_a_manufacturer_that_contradicts_the_manual(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine)
    r = client.post(f"/machines/{machine.id}/manual-parts/{x.id}/confirm", json={"manufacturer": "Siemens"})
    assert r.status_code == 422 and "Rockwell Automation" in r.json()["error"]["message"]


def test_confirm_refuses_rows_whose_quote_does_not_name_the_part(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine, quote="Use only original spare parts.")
    r = client.post(f"/machines/{machine.id}/manual-parts/{x.id}/confirm", json={})
    assert r.status_code == 409 and fake.parts == {}


def test_confirm_row_of_another_machine_is_404(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine, machine_id=uuid4())
    assert client.post(f"/machines/{machine.id}/manual-parts/{x.id}/confirm", json={}).status_code == 404


def test_reject_with_reason_then_confirm_is_409(env):
    client, _, fake, machine, _ = env
    x = seed(fake, machine)
    url = f"/machines/{machine.id}/manual-parts/{x.id}"
    assert client.post(f"{url}/reject", json={"reason": ""}).status_code == 422
    r = client.post(f"{url}/reject", json={"reason": "Not a spare, it is the machine itself"})
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["review_reason"].startswith("Not")
    assert client.post(f"{url}/confirm", json={}).status_code == 409


M, X, D = uuid4(), uuid4(), uuid4()


@pytest.mark.parametrize("method,path,scope", [
    ("post", f"/machines/{M}/manuals", "ingest:write"),
    ("get", f"/machines/{M}/manuals", "plant:read"),
    ("get", f"/machines/{M}/manuals/{D}/pages/1", "plant:read"),
    ("get", f"/machines/{M}/manual-parts", "plant:read"),
    ("post", f"/machines/{M}/manual-parts/{X}/confirm", "review:write"),
    ("post", f"/machines/{M}/manual-parts/{X}/reject", "review:write"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(manuals.router)
    others = SCOPES - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    if path.endswith("/manuals") and method == "post":
        kw = {"files": {"file": ("m.pdf", servo_press_manual(), "application/pdf")}}
    elif method == "post":
        kw = {"json": {"reason": "x"}}
    else:
        kw = {}
    r = getattr(c, method)(path, **kw)
    assert r.status_code == 403, (path, r.status_code, r.text)


# ---- unit: pure helpers -------------------------------------------------------------------

def test_part_out_never_reports_a_catalog_part_for_unconfirmed_rows(env):
    _, _, fake, machine, _ = env
    from store.manual_parts import ManualPart
    out = manuals.part_out(ManualPart(seed(fake, machine), None, None, None))
    assert out.catalog_part_id is None and out.status == "proposed"
