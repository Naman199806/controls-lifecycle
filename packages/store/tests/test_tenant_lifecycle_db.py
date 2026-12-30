"""Brief 303 on a real Postgres: seed EVERY tenant table (read from the schema) for two companies, export one, delete
it, and prove nothing of it is left while the other is untouched. A new tenant table that cannot be seeded, exported or
deleted fails here. Also two-person approval, the signed certificate's content, and photo retention. Synthetic data."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import service_session, tenant_admin, tenant_delete, tenant_export, tenant_session
from store.errors import StoreError, StoreInvalidInput, StoreInvalidTransition, StoreNotFound

from tenant_seed import seed


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW, LATER
    NOW = datetime.now(timezone.utc)
    LATER = NOW + timedelta(days=8)


#: public tables that hold no company rows, so deletion has nothing to do there. A NEW table without a tenant_id fails
#: ``test_every_table_is_a_company_table_or_knowingly_not`` until somebody decides which it is.
NOT_COMPANY_TABLES = {
    "catalog_part", "firmware_version", "lifecycle_record", "manufacturer", "successor_link", "machine_profile",
    "swap_record",                                                   # shared catalog, anonymous swap outcomes
    "oem_field_stat", "oem_invite", "oem_member", "oem_org", "oem_product", "oem_publication",
    "oem_publication_version",                                       # equipment makers' own records
    "design_partner_loi", "pipeline_prospect",                       # our sales records (named on the certificate)
    "collector_release",                                             # signed collector releases, the same for every company (302)
    "connection_value_store",                                        # one switch for the whole server (381)
    "schema_migrations", "tenant", "tenant_deletion_log",
}


class LocalDocs:
    """The shape of jobqueue's LocalDocumentStore (the store package does not import jobqueue)."""

    def __init__(self, root):
        self.root = root

    def put(self, ref, tenant, data):
        path = self.root / str(tenant) / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _new_company(engine, name):
    tid_owner = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": tid_owner})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": tid_owner})
        second = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": second})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'admin')"),
                     {"t": tid, "u": second})
    return tid, tid_owner, second


@pytest.fixture(scope="module")
def world(engine, tmp_path_factory):
    a = _new_company(engine, f"Sample Plant A {uuid.uuid4().hex[:6]}")
    b = _new_company(engine, f"Sample Plant B {uuid.uuid4().hex[:6]}")
    schema, failed = seed(engine, [(a[0], a[1]), (b[0], b[1])])
    assert failed == {}, ("these tenant tables could not be seeded: add the value the schema cannot give to "
                          "tenant_seed.OVERRIDES, then check export and delete cover them")
    docs = LocalDocs(tmp_path_factory.mktemp("objects"))
    for tid in (a[0], b[0]):
        docs.put("docs/manual.pdf", tid, b"%PDF sample manual")
        docs.put("floor/photo.jpg", tid, b"sample photo bytes")
        docs.put("exports/old.zip", tid, b"an earlier export")
    with engine.begin() as conn:
        # a reading in a day partition and a negative value (must stay a number in the CSV)
        conn.execute(text("select ts_ensure_partitions(:a, :a)"), {"a": NOW})
        conn.execute(text("update tag_reading set value = -5.5 where tenant_id = :t"), {"t": a[0]})
        conn.execute(text("update plant set name = '=Sample Plant' where tenant_id = :t"), {"t": a[0]})
        conn.execute(text("update document set storage_path = :p, filename = 'Manual (1).pdf' where tenant_id = :t"),
                     {"p": f"{a[0]}/docs/manual.pdf", "t": a[0]})
    return {"a": a, "b": b, "schema": schema, "docs": docs}


def _counts(engine, schema, tid):
    with engine.begin() as conn:
        out = {t: conn.execute(text(f'select count(*) from "{t}" where "{c}" = :t'), {"t": str(tid)}).scalar_one()
               for t, c in schema.tables.items()}
        out["tenant"] = conn.execute(text("select count(*) from tenant where id = :t"), {"t": tid}).scalar_one()
    return out


def test_every_table_is_a_company_table_or_knowingly_not(world, engine):
    with engine.begin() as conn:
        every = {r[0] for r in conn.execute(text(
            "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' "
            "and c.relkind in ('r', 'p') and not c.relispartition"))}
    assert every - set(world["schema"].tables) - NOT_COMPANY_TABLES == set()
    counts = _counts(engine, world["schema"], world["a"][0])
    assert [t for t, n in counts.items() if not n and t not in tenant_export.JOB_TABLES] == []   # every table seeded


def test_export_has_every_table_file_and_checksum(world, engine, tmp_path):
    tid = world["a"][0]
    out = tmp_path / "export.zip"
    seen: list[str] = []
    with service_session(engine) as s:
        res = tenant_export.write_export(s, tid, out, world["docs"], progress=seen.append)
    counts = _counts(engine, world["schema"], tid)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        manifest = json.loads(z.read("manifest.json"))
        for table, n in counts.items():
            assert manifest["tables"][table] == n, table
            assert f"tables/{table}.csv" in names
            rows = list(csv.reader(io.StringIO(z.read(f"tables/{table}.csv").decode())))
            assert len(rows) - 1 == n, table
        for path, check in manifest["checksums"].items():
            data = z.read(path)
            assert hashlib.sha256(data).hexdigest() == check["sha256"] and len(data) == check["bytes"], path
        assert set(manifest["checksums"]) == names - {"manifest.json"}
        import pyarrow.parquet as pq

        for table in tenant_export.READING_TABLES:
            got = pq.read_table(io.BytesIO(z.read(f"readings/{table}.parquet")))
            assert got.num_rows == counts[table] and f"tables/{table}.json" not in names
        assert pq.read_table(io.BytesIO(z.read("readings/tag_reading.parquet")))["value"].to_pylist() == [-5.5]
        assert "-5.5" in z.read("tables/tag_reading.csv").decode() and "'-5.5" not in z.read("tables/tag_reading.csv").decode()
        assert "'=Sample Plant" in z.read("tables/plant.csv").decode()
        assert json.loads(z.read("tables/plant.json"))[0]["name"] == "=Sample Plant"
        # files: the document under its own name, the photo under its ref, earlier exports left out
        doc = [f for f in manifest["files"] if f.get("document_id") and f["included"]]
        assert len(doc) == 1 and doc[0]["path"].endswith("_Manual__1_.pdf") and z.read(doc[0]["path"]).startswith(b"%PDF")
        assert z.read("files/floor/photo.jpg") == b"sample photo bytes"
        assert not [n for n in names if "old.zip" in n]
        # secrets and the other company never appear
        assert "hash" in manifest["dropped_columns"]["api_key"]
        everything = b"".join(z.read(n) for n in names if n.startswith("tables/"))
        assert str(world["b"][0]).encode() not in everything
    assert res.table_count == len(counts) and res.file_count == 2 and res.size_bytes == out.stat().st_size
    assert "tag_reading" in seen


def _ask(engine, company, name):
    tid, owner, _ = company
    with tenant_session(engine, tid, owner) as s:
        for d in tenant_admin.list_deletions(s):
            if d.status == "pending":
                tenant_admin.cancel_deletion(s, d.id)
        return tenant_admin.request_deletion(s, reason="Sample pilot ended", confirm_name=name)


def _name(engine, tid):
    with engine.begin() as conn:
        return conn.execute(text("select name from tenant where id = :t"), {"t": tid}).scalar_one()


def _sign(data: bytes):
    return "sig:" + hashlib.sha256(data).hexdigest(), "sample-public-key"


def test_delete_needs_two_people_and_the_hold_then_removes_everything(world, engine):
    a, b, schema = world["a"], world["b"], world["schema"]
    tid, owner, second = a
    d = _ask(engine, a, _name(engine, tid))

    def run(request_id=d.id, now=LATER, remove=lambda t: 0):
        with service_session(engine) as s:
            return tenant_delete.execute(s, request_id, remove_files=remove, sign=_sign, backup_days=30, now=now)

    with pytest.raises(StoreInvalidTransition, match="second"):
        run()                                                          # nobody approved
    with tenant_session(engine, tid, owner) as s:
        with pytest.raises(StoreInvalidTransition, match="you asked"):
            tenant_delete.approve(s, d.id)
        with pytest.raises(StoreNotFound):
            tenant_delete.approve(s, uuid.uuid4())
    with pytest.raises(Exception, match="second person"):
        with engine.begin() as conn:                                   # not even the service role can skip it
            conn.execute(text("set local role service_role"))
            conn.execute(text("update deletion_request set status = 'executed' where id = :i"), {"i": d.id})
    with tenant_session(engine, b[0], b[1]) as s:
        with pytest.raises(StoreNotFound):
            tenant_delete.approve(s, d.id)                             # another company
    with pytest.raises(Exception, match="second owner"):
        with tenant_session(engine, tid, owner) as s:                  # nor the requester by naming someone else
            s.conn.execute(text("update deletion_request set approved_by = :u, approved_at = now() where id = :i"),
                           {"u": second, "i": d.id})
    with tenant_session(engine, tid, second) as s:
        approved = tenant_delete.approve(s, d.id)
        assert approved.approved_by == second and approved.hold_until - approved.approved_at >= timedelta(days=7)
        with pytest.raises(StoreInvalidTransition, match="already approved"):
            tenant_delete.approve(s, d.id)
    with pytest.raises(StoreInvalidTransition, match="hold"):
        run(now=NOW)
    with service_session(engine) as s:
        assert d.id not in [x.id for x in tenant_delete.due(s, NOW)]
        assert d.id in [x.id for x in tenant_delete.due(s, LATER)]

    def broken(tenant_id):
        raise OSError("storage down")

    before_a = _counts(engine, schema, tid)
    with pytest.raises(OSError):
        run(remove=broken)
    assert _counts(engine, schema, tid) == before_a                    # nothing removed, it can be run again

    before_b = _counts(engine, schema, b[0])
    removed: list[uuid.UUID] = []
    res = run(remove=lambda t: removed.append(t) or 3)

    after = _counts(engine, schema, tid)
    assert {t: n for t, n in after.items() if n} == {}                 # zero rows, every table, partitions included
    with engine.begin() as conn:
        assert conn.execute(text("select count(*) from tag_reading_default where tenant_id = :t"), {"t": tid}).scalar_one() == 0
    assert _counts(engine, schema, b[0]) == before_b                   # the other company is untouched
    assert removed == [tid]
    cert = res.certificate
    assert cert["row_counts"]["tag_reading"] == 1 and cert["files_removed"] == 3 and cert["rows_left"] == 0
    assert set(cert["row_counts"]) == {t for t, n in before_a.items() if n}
    assert cert["total_rows"] == sum(before_a.values()) and cert["approved_by"] == str(second)
    assert cert["collector_keys_deauthorised"] == 1 and any("plant PC" in n for n in cert["not_covered"])
    assert cert["backups"]["retention_days"] == 30
    assert res.signature == _sign(tenant_delete.canonical(cert))[0]
    with service_session(engine) as s:
        proof = tenant_admin.deletion_log(s, tid)
        assert proof[0]["certificate"] == cert and proof[0]["signature"] == res.signature
    with pytest.raises(StoreNotFound):
        run()                                                          # the request went with the company


def test_cancelled_requests_cannot_be_approved_or_run(world, engine):
    b = world["b"]
    d = _ask(engine, b, _name(engine, b[0]))
    with tenant_session(engine, b[0], b[2]) as s:
        tenant_admin.cancel_deletion(s, d.id)
        with pytest.raises(StoreInvalidTransition, match="cancelled"):
            tenant_delete.approve(s, d.id)
    with service_session(engine) as s:
        with pytest.raises(StoreInvalidTransition, match="cancelled"):
            tenant_delete.execute(s, d.id, remove_files=lambda t: 0, sign=_sign, backup_days=30, now=LATER)
        with pytest.raises(StoreNotFound):
            tenant_delete.execute(s, uuid.uuid4(), remove_files=lambda t: 0, sign=_sign, backup_days=30)


def test_photo_retention(world, engine):
    tid, owner, _ = world["b"]
    with tenant_session(engine, tid, owner) as s:
        with pytest.raises(StoreInvalidInput):
            tenant_delete.put_photo_days(s, 5)
        assert tenant_delete.put_photo_days(s, 90) == 90 and tenant_delete.get_photo_days(s, tid) == 90
    with engine.begin() as conn:
        conn.execute(text("update floor_log set photo_ref = 'floor/photo.jpg', photo_media_type = 'image/jpeg' "
                          "where tenant_id = :t"), {"t": tid})
        conn.execute(text("update ticket_attachment set mime = 'image/png', storage_key = 'tickets/a.png', "
                          "preview_key = 'tickets/a-small.png', hidden_at = null where tenant_id = :t"), {"t": tid})
    with service_session(engine) as s:
        assert tid in tenant_delete.retention_targets(s)
        assert tenant_delete.expired_photos(s, tid, NOW) == []
        old = tenant_delete.expired_photos(s, tid, NOW + timedelta(days=100))
        assert {"floor/photo.jpg", "tickets/a.png", "tickets/a-small.png"} <= set(old)
    with engine.begin() as conn:
        assert conn.execute(text("select hidden_at is not null from ticket_attachment where tenant_id = :t"),
                            {"t": tid}).scalar_one()
    with tenant_session(engine, tid, owner) as s:
        tenant_delete.put_photo_days(s, None)
    with service_session(engine) as s:
        assert tenant_delete.expired_photos(s, tid, NOW + timedelta(days=5000)) == []


def test_record_retention_is_admin_only_and_has_plain_words(world, engine):
    tid, owner, _ = world["b"]
    member = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": member})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tid, "u": member})
    with tenant_session(engine, tid, member) as s:
        with pytest.raises(Exception, match="owners and admins"):
            tenant_delete.put_record_retention(s, audit_days=400, photo_days=None)
    with tenant_session(engine, tid, owner) as s:
        with pytest.raises(StoreInvalidInput):
            tenant_delete.put_record_retention(s, audit_days=100, photo_days=None)
        got = tenant_delete.put_record_retention(s, audit_days=1095, photo_days=180)
    assert (got.audit_days, got.photo_days) == (1095, 180)
    lines = tenant_delete.record_lines(got)
    assert [x["kept"] for x in lines] == ["180 days", "1095 days (about 3 years)"]
    assert tenant_delete.record_lines(tenant_delete.RecordRetention(365, None))[0]["kept"] == "kept"


# ---- the document store forms (no database) ------------------------------------------------------------------------

class FakeS3Client:
    def __init__(self, objects):
        self.objects, self.uploaded = objects, []

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        at = int(ContinuationToken or 0)
        page = {"Contents": [{"Key": k} for k in keys[at:at + 1]]}
        if at + 1 < len(keys):
            page["NextContinuationToken"] = str(at + 1)
        return page

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        del self.objects[Key]

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        self.objects[key] = open(path, "rb").read()
        self.uploaded.append(ExtraArgs)


def test_storage_helpers_local_and_s3(tmp_path):
    from types import SimpleNamespace as NS

    tid, other = str(uuid.uuid4()), str(uuid.uuid4())
    client = FakeS3Client({f"{tid}/a.txt": b"A", f"{tid}/b/c.txt": b"C", f"{other}/x": b"X"})
    s3 = NS(config=NS(bucket="sample", sse="AES256"), client=client)
    source = tmp_path / "zip"
    source.write_bytes(b"PK")
    local = LocalDocs(tmp_path / "objects")
    local.put("a.txt", tid, b"A")
    local.put("b/c.txt", tid, b"C")
    local.put("x", other, b"X")
    for docs in (s3, local):
        assert tenant_export.list_files(docs, tid) == ["a.txt", "b/c.txt"]
        assert b"".join(tenant_export.read_file(docs, tid, "b/c.txt")) == b"C"
        tenant_export.put_path(docs, tid, "exports/e.zip", source)
        assert b"".join(tenant_export.read_file(docs, tid, "exports/e.zip")) == b"PK"
        assert tenant_export.delete_file(docs, tid, "a.txt") is True
        assert tenant_export.delete_file(docs, tid, "a.txt") is False
        assert tenant_export.list_files(docs, other) == ["x"]
    assert client.uploaded == [{"ContentType": "application/zip", "ServerSideEncryption": "AES256"}]
    with pytest.raises(StoreError):
        list(tenant_export.read_file(local, tid, f"../{other}/x"))
    assert tenant_export.delete_file(local, tid, f"../{other}/x") is False
    with pytest.raises(StoreError, match="listed"):
        tenant_export.list_files(object(), tid)


def test_links_and_secrets():
    env = tenant_export.link_secret
    assert env({"EXPORT_LINK_SECRET": "a", "SUPABASE_JWT_SECRET": "b"}) == "a" and env({"SUPABASE_JWT_SECRET": "b"}) == "b"
    assert env({"APP_ENV": "dev"}) == tenant_export.DEV_LINK_SECRET and env({}) is None
    url = tenant_export.sign_link("t", "e", datetime(2030, 1, 1, tzinfo=timezone.utc), "k")
    assert url.startswith("/tenant/exports/e/download?t=t&e=1893456000&s=")
