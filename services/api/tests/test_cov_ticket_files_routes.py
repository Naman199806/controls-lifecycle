"""Coverage for api.routes.ticket_files (brief 267): upload, signed links, public download, hide, samples."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as N

import pytest
import store
from jobqueue import LocalDocumentStore, configure_documents

from api.routes import ticket_files as tf
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal, repo
from v3_harness import TENANT_A, TENANT_B, USER_B

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
TID, AID = uuid.uuid4(), uuid.uuid4()


def _ticket(**kw):
    uid = str(uuid.uuid4())
    d = dict(id=TID, plant_id=uuid.uuid4(), number=7, title="Jam", description="", kind="work_order", status="new", priority="normal",
             team="Maintenance", labels=[], line_id=None, machine_id=None, due_on=None, restricted=False, wait_reason=None,
             close_reason=None, duplicate_of=None, source={}, fault_code=None, stop_minutes=None, cause=None, cause_source=None,
             parts_note="", project_id=None, created_by_name="Ana", created_at=NOW, updated_at=NOW, comment_count=0,
             attachment_count=1, owner_id=uid, owner_name="Ana", assignees=[], events=[], attachments=[], links=[], followers=[])
    d.update(kw)
    return d


def _png():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("FILE_LINK_SECRET", "cov-secret")
    install_session(monkeypatch)
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    c, who = client_for(tf.router, tf.public_router, scopes=WRITE)
    monkeypatch.setattr(tf, "_bucket", N(take=lambda *a, **k: (True, 0)))
    yield c, who, docs
    configure_documents(None)


def test_upload_stores_original_and_preview_then_records(monkeypatch, env):
    c, who, docs = env
    r = repo(monkeypatch, "tickets", find_upload=None, get=_ticket(), record_upload=None)
    got = c.post(f"/tickets/{TID}/files", params={"name": "../a b.png", "your_name": " Ana ", "upload_id": "up-12345678"},
                 content=_png(), headers={"content-type": "image/PNG; charset=x"})
    assert got.status_code == 201, got.text
    kw = r.record_upload.call_args.kwargs
    assert kw["name"] == "b.png" or kw["name"].endswith("b.png")
    assert kw["mime"] == "image/png" and kw["preview_key"].endswith("-preview.jpg") and kw["upload_id"] == "up-12345678"
    assert r.record_upload.call_args.args[2][1] == "Ana"
    assert kw["storage_key"].startswith(f"tickets/{TENANT_A}/{TID}/")
    assert docs.get(kw["storage_key"], TENANT_A) == _png()


def test_upload_pdf_has_no_preview_and_repeat_upload_id_is_idempotent(monkeypatch, env):
    c, _, _ = env
    r = repo(monkeypatch, "tickets", find_upload=None, get=_ticket(), record_upload=None)
    c.post(f"/tickets/{TID}/files", params={"name": "m.pdf", "your_name": "Ana"}, content=b"%PDF-1.4 x",
           headers={"content-type": "application/pdf"})
    assert r.record_upload.call_args.kwargs["preview_key"] is None
    r.record_upload.reset_mock()
    r.find_upload.return_value = {"id": "already"}
    again = c.post(f"/tickets/{TID}/files", params={"name": "m.pdf", "your_name": "Ana", "upload_id": "up-12345678"}, content=b"x")
    assert again.status_code == 201 and not r.record_upload.called


def test_upload_refusals_empty_too_large_missing_ticket_and_scope(monkeypatch, env):
    c, who, _ = env
    r = repo(monkeypatch, "tickets", find_upload=None, get=_ticket(), record_upload=None)
    q = {"name": "a.bin", "your_name": "Ana"}
    empty = c.post(f"/tickets/{TID}/files", params=q, content=b"")
    assert empty.status_code in (400, 422) and "empty" in empty.text
    monkeypatch.setattr(tf, "MAX_BYTES", 5)
    big = c.post(f"/tickets/{TID}/files", params=q, content=b"123456")
    assert big.status_code in (400, 413, 422) and "25 MB" in big.text
    streamed = c.post(f"/tickets/{TID}/files", params=q, content=iter([b"123", b"456"]))      # no Content-Length header
    assert streamed.status_code in (400, 413, 422) and "25 MB" in streamed.text
    declared = c.post(f"/tickets/{TID}/files", params=q, content=b"1", headers={"content-length": "999"})
    assert declared.status_code != 201
    monkeypatch.setattr(tf, "MAX_BYTES", 25 * 1024 * 1024)
    assert c.post(f"/tickets/{TID}/files", params={"name": "", "your_name": "A"}, content=b"x").status_code == 422
    assert c.post(f"/tickets/{TID}/files", params={"name": "a", "your_name": "A", "upload_id": "short"}, content=b"x").status_code == 422
    r.get.side_effect = store.StoreNotFound("ticket")                    # another company's ticket
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.post(f"/tickets/{TID}/files", params=q, content=b"x").status_code == 404
    who.current = principal(scopes=READ)
    assert c.post(f"/tickets/{TID}/files", params=q, content=b"x").status_code == 403
    assert r.record_upload.call_count == 0


def test_link_then_public_download_inline_and_attachment(monkeypatch, env):
    c, who, docs = env
    key = f"tickets/{TENANT_A}/{TID}/pic.png"
    docs.put(key, TENANT_A, _png())
    docs.put(f"tickets/{TENANT_A}/{TID}/doc.pdf", TENANT_A, b"%PDF")
    r = repo(monkeypatch, "tickets", attachment_file={"storage_key": key, "preview_key": None, "mime": "image/png", "name": "pic.png"})
    link = c.get(f"/ticket-attachments/{AID}/link").json()
    assert link["url"].startswith("/public/ticket-files/") and link["mime"] == "image/png"
    got = c.get(link["url"])
    assert got.status_code == 200 and got.content == _png() and got.headers["content-disposition"].startswith("inline")
    assert got.headers["cache-control"] == "private, no-store" and got.headers["x-content-type-options"] == "nosniff"
    prev = {"storage_key": key, "preview_key": f"tickets/{TENANT_A}/{TID}/p.jpg", "mime": "image/png", "name": "pic.png"}
    r.attachment_file.return_value = prev
    assert c.get(f"/ticket-attachments/{AID}/link", params={"preview": "true"}).json()["mime"] == "image/jpeg"
    r.attachment_file.return_value = {"storage_key": f"tickets/{TENANT_A}/{TID}/doc.pdf", "preview_key": None,
                                      "mime": "application/pdf", "name": "ünï.pdf"}
    pdf = c.get(c.get(f"/ticket-attachments/{AID}/link", params={"preview": "true"}).json()["url"])
    assert pdf.headers["content-disposition"].startswith("attachment") and pdf.headers["content-type"] == "application/octet-stream"
    r.attachment_file.side_effect = store.StoreNotFound("attachment")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=READ)
    assert c.get(f"/ticket-attachments/{AID}/link").status_code == 404


def test_public_download_rejects_bad_expired_missing_and_throttled(monkeypatch, env):
    c, _, docs = env
    assert c.get("/public/ticket-files/junk.token").status_code == 404
    token, _ = tf.sign_link(tenant_id=TENANT_A, key=f"tickets/{TENANT_A}/{TID}/gone.png", name="g.png", mime="image/png")
    assert c.get(f"/public/ticket-files/{token}").status_code == 404                # no such document
    old, _ = tf.sign_link(tenant_id=TENANT_A, key=f"tickets/{TENANT_A}/{TID}/x", name="x", mime="image/png", now=1)
    assert c.get(f"/public/ticket-files/{old}").status_code == 404                  # expired
    monkeypatch.setattr(tf, "_bucket", N(take=lambda *a, **k: (False, 1)))
    assert c.get(f"/public/ticket-files/{token}").status_code == 429


def test_hide_file_and_admin_flag(monkeypatch, env):
    c, who, _ = env
    r = repo(monkeypatch, "tickets", hide_attachment=_ticket())
    monkeypatch.setattr(store, "routing", N(is_admin=lambda s: True), raising=False)
    got = c.delete(f"/ticket-attachments/{AID}", params={"your_name": " Ana "})
    assert got.status_code == 200 and got.json()["number"] == 7
    assert r.hide_attachment.call_args.args[2][1] == "Ana" and r.hide_attachment.call_args.kwargs == {"admin": True}
    assert c.delete(f"/ticket-attachments/{AID}").status_code == 422
    r.hide_attachment.side_effect = store.StoreNotFound("attachment")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.delete(f"/ticket-attachments/{AID}", params={"your_name": "A"}).status_code == 404
    who.current = principal(scopes=READ)
    assert c.delete(f"/ticket-attachments/{AID}", params={"your_name": "A"}).status_code == 403


def test_load_samples(monkeypatch, env):
    c, who, _ = env
    r = repo(monkeypatch, "tickets", load_samples=[_ticket(), _ticket(number=8)])
    pid = uuid.uuid4()
    got = c.post(f"/plants/{pid}/tickets/samples", json={"your_name": "Ana"})
    assert got.status_code == 201 and [t["number"] for t in got.json()] == [7, 8]
    assert c.post(f"/plants/{pid}/tickets/samples", json={"your_name": ""}).status_code == 422
    r.load_samples.side_effect = store.StoreNotFound("plant")
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.post(f"/plants/{pid}/tickets/samples", json={"your_name": "A"}).status_code == 404
    who.current = principal(scopes=READ)
    assert c.post(f"/plants/{pid}/tickets/samples", json={"your_name": "A"}).status_code == 403


def test_docs_and_secret_helpers(monkeypatch):
    configure_documents(None)
    monkeypatch.delenv("FILE_LINK_SECRET", raising=False)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "jwt")
    assert tf._secret() == b"jwt"
