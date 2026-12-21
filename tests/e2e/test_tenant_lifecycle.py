"""Brief 303 end to end on Postgres: the API queues the export, the worker builds it and emails a 7-day link, the zip
downloads with that link; two admins approve a deletion; after the hold the worker removes rows, files and collector
keys and emails a certificate that verifies with its public key. Retention removes old photos. Synthetic sample data."""
from __future__ import annotations

import base64
import copy
import io
import json
import os
import sys
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

SCOPES = frozenset({"plant:read", "plant:write"})
ENV = {"APP_ENV": "test", "DELETION_SIGNING_KEY": base64.b64encode(b"k" * 32).decode(),
       "PUBLIC_API_URL": "https://api.example.com/", "BACKUP_RETENTION_DAYS": "35"}


@pytest.fixture(scope="module")
def engine():
    if not os.environ.get("STORE_TEST_DATABASE_URL"):
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    with eng.begin() as conn:                                 # Supabase's auth.users has it; the shim does not
        conn.execute(text("alter table auth.users add column if not exists email text"))
    yield eng
    eng.dispose()


def _user(conn, tenant, role, email):
    uid = uuid.uuid4()
    conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": uid, "e": email})
    conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                 {"t": tenant, "u": uid, "r": role})
    return str(uid)


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    from api.core.auth import Principal
    from api.routes import data_lifecycle, tenant_admin
    from jobqueue import LocalDocumentStore, configure_documents, set_dispatcher
    from v3_harness import make_client
    from worker.jobs_alerts import MemoryEmailProvider, configure as configure_email
    from worker.jobs_tenant_export import run_export

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.tenant_admin.get_engine", lambda: engine)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("EXPORT_LINK_SECRET", raising=False)
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    mail = MemoryEmailProvider()
    configure_email(provider=mail)
    set_dispatcher(lambda kind, kw: run_export(engine, docs, tenant_id=kw["tenant_id"], user_id=kw["user_id"],
                                               export_id=kw["export_id"], email=kw["email"]))
    name = f"Sample Foods {uuid.uuid4().hex[:6]}"
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one())
        owner = _user(conn, tid, "owner", "owner@sample.example.com")
        second = _user(conn, tid, "admin", "second@sample.example.com")
        conn.execute(text("insert into api_key (tenant_id, name, prefix, hash) values (:t, 'collector', 'abcd1234', :h)"),
                     {"t": tid, "h": uuid.uuid4().hex * 2})
    docs.put("docs/manual.pdf", tid, b"%PDF sample")
    client, who = make_client(tenant_admin.router, data_lifecycle.router)

    def sign_in(user, email):
        who.current = Principal("user", user, tid, SCOPES, email=email)

    yield {"c": client, "as": sign_in, "tid": tid, "owner": owner, "second": second, "name": name, "docs": docs,
           "mail": mail, "root": tmp_path}
    set_dispatcher(None)
    configure_email()
    configure_documents(None)


def test_export_then_delete(world, engine):
    from worker.jobs_tenant_delete import run_due, verify

    c, tid, mail = world["c"], world["tid"], world["mail"]
    world["as"](world["owner"], "owner@sample.example.com")

    r = c.post("/tenant/exports")
    assert r.status_code == 202
    got = c.get(f"/tenant/exports/{r.json()['id']}").json()
    assert got["status"] == "ready" and got["file_count"] == 1
    ttl = datetime.fromisoformat(got["expires_at"]) - datetime.fromisoformat(got["ready_at"])
    assert ttl == timedelta(days=7)
    sent = mail.outbox[-1]
    assert sent.to == "owner@sample.example.com" and "https://api.example.com/tenant/exports/" in sent.text
    link = sent.text.split("https://api.example.com", 1)[1].split()[0]
    z = c.get(link)                                                       # the emailed link needs no session
    assert z.status_code == 200
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["tables"]["api_key"] == 1 and "readings/tag_reading.parquet" in zf.namelist()
        assert "hash" in manifest["dropped_columns"]["api_key"]

    d = c.post("/tenant/deletion-requests", json={"reason": "Pilot over", "confirm_name": world["name"]}).json()
    later = datetime.now(timezone.utc) + timedelta(days=7, minutes=5)
    assert run_due(engine, world["docs"], env=ENV, now=later)["due"] == 0          # one person is not enough
    world["as"](world["second"], "second@sample.example.com")
    assert c.post(f"/tenant/deletion-requests/{d['id']}/approve").status_code == 200
    assert run_due(engine, world["docs"], env=ENV)["due"] == 0                     # on hold
    with pytest.raises(Exception, match="nothing was deleted"):
        run_due(engine, world["docs"], env={}, now=later)                          # no signing key

    mail.outbox.clear()
    res = run_due(engine, world["docs"], env=ENV, now=later)
    assert res["failed"] == 0 and [x["tenant_id"] for x in res["deleted"]] == [tid]
    assert [p for p in (world["root"] / tid).rglob("*") if p.is_file()] == []      # files and the export zip
    with engine.begin() as conn:
        assert conn.execute(text("select count(*) from api_key where tenant_id = :t"), {"t": tid}).scalar_one() == 0
        log = conn.execute(text("select certificate, signature, public_key, files_removed from tenant_deletion_log "
                                "where deleted_tenant_id = :t"), {"t": tid}).one()
    assert log.files_removed == 2 and log.certificate["collector_keys_deauthorised"] == 1
    assert log.certificate["backups"]["retention_days"] == 35
    assert verify(log.certificate, log.signature, log.public_key)
    forged = copy.deepcopy(log.certificate)
    forged["total_rows"] = 0
    assert not verify(forged, log.signature, log.public_key)
    assert sorted(m.to for m in mail.outbox) == ["owner@sample.example.com", "second@sample.example.com"]
    assert log.signature in mail.outbox[0].text and "plant PC" in mail.outbox[0].text


def test_retention_settings_and_old_photos(world, engine):
    from worker.jobs_tenant_delete import apply_retention

    c, tid = world["c"], world["tid"]
    world["as"](world["owner"], "owner@sample.example.com")
    assert c.put("/settings/record-retention", json={"audit_days": 730, "photo_days": 30}).status_code == 200
    got = c.get("/settings/record-retention").json()
    assert got["audit_days"] == 730 and got["photo_days"] == 30
    world["docs"].put("floor/old.jpg", tid, b"sample")
    with engine.begin() as conn:
        plant = conn.execute(text("insert into plant (tenant_id, name) values (:t, 'P') returning id"), {"t": tid}).scalar_one()
        line = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'L') returning id"),
                            {"t": tid, "p": plant}).scalar_one()
        machine = conn.execute(text("insert into machine (tenant_id, line_id, name) values (:t, :l, 'M') returning id"),
                               {"t": tid, "l": line}).scalar_one()
        conn.execute(text("insert into floor_log (id, tenant_id, machine_id, client_id, content_hash, photo_ref, "
                          "photo_media_type, logged_at) values (gen_random_uuid(), :t, :m, gen_random_uuid(), :h, 'floor/old.jpg', 'image/jpeg', now())"),
                     {"t": tid, "m": machine, "h": "a" * 64})
    assert apply_retention(engine, world["docs"])["photos_removed"] == 0            # still new
    out = apply_retention(engine, world["docs"], now=datetime.now(timezone.utc) + timedelta(days=31))
    assert out["photos_removed"] == 1 and out["failed"] == 0
    assert not (world["root"] / tid / "floor" / "old.jpg").exists()
    assert (world["root"] / tid / "docs" / "manual.pdf").exists()
