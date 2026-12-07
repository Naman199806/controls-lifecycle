"""store.documents: validation (no DB) and dedupe / tenant isolation / listing (real Postgres + RLS)."""
from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace

import pytest

from parser import Device
from store import StoreNotFound, devices, lines, machines, plants
from store import documents
from store.errors import StoreInvalidInput


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dev(name):
    return Device(name=name, catalog_number="1756-L61", series="B", raw_catalog_number="1756-L61/B",
                  vendor="Rockwell Automation", firmware="20.11", parent=None, slot=0, address=None,
                  keying=None)


_S = SimpleNamespace(tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), conn=None)


@pytest.mark.parametrize("kw,field", [
    (dict(kind="exe"), "kind"),
    (dict(sha256="abc"), "sha256"),
    (dict(sha256="G" * 64), "sha256"),
    (dict(size_bytes=-1), "size_bytes"),
    (dict(storage_ref=""), "storage_ref"),
])
def test_create_rejects_bad_input_before_sql(kw, field):
    args = dict(kind="l5x", filename="a.L5X", sha256="a" * 64, size_bytes=1, storage_ref="t/a")
    args.update(kw)
    with pytest.raises(StoreInvalidInput) as e:
        documents.create(_S, **args)
    assert e.value.code == "STORE_INVALID_INPUT" and e.value.details["field"] == field


# --- DB-backed -------------------------------------------------------------------------------

def test_create_and_get_roundtrip(a):
    data = b"<RSLogix5000Content/> roundtrip " + uuid.uuid4().bytes
    with a() as s:
        d = documents.create(s, "l5x", "line1.L5X", sha(data), len(data), "tenant/ref-1")
        got = documents.get(s, d.id)
    assert got == d
    assert (got.kind, got.filename, got.sha256, got.size_bytes, got.storage_ref) == (
        "l5x", "line1.L5X", sha(data), len(data), "tenant/ref-1")
    assert got.status == "uploaded" and got.uploaded_by == s.user_id


def test_dedupe_by_tenant_and_sha256_returns_existing_row(a):
    data = b"same bytes " + uuid.uuid4().bytes
    with a() as s:
        first = documents.create(s, "l5x", "a.L5X", sha(data), len(data), "t/ref-a")
    with a() as s:
        again = documents.create(s, "l5x", "renamed.L5X", sha(data).upper(), len(data), "t/ref-b")
    assert again.id == first.id
    assert again.filename == "a.L5X" and again.storage_ref == "t/ref-a"


def test_same_file_in_two_tenants_is_two_rows_and_isolated(a, b):
    data = b"shared bytes " + uuid.uuid4().bytes
    with a() as s:
        da = documents.create(s, "aml", "x.aml", sha(data), len(data), "ta/x")
    with b() as s:
        db_ = documents.create(s, "aml", "x.aml", sha(data), len(data), "tb/x")
        assert db_.id != da.id
        with pytest.raises(StoreNotFound):
            documents.get(s, da.id)
        assert documents.get_by_sha256(s, sha(data)).id == db_.id
    with a() as s:
        with pytest.raises(StoreNotFound):
            documents.get(s, db_.id)


def test_list_by_machine_and_plant_paginated_and_isolated(a, b):
    with a() as s:
        p = plants.create(s, "P")
        m1 = machines.create(s, lines.create(s, p.id, "L1").id, "M1")
        m2 = machines.create(s, lines.create(s, p.id, "L2").id, "M2")
        docs = []
        for i, m in enumerate((m1, m1, m2)):
            data = f"doc {i} {uuid.uuid4()}".encode()
            d = documents.create(s, "l5x", f"{i}.L5X", sha(data), len(data), f"t/{i}")
            devices.upsert_from_ingest(s, m.id, d.id, [dev(f"PLC{i}")])
            docs.append(d)
        unlinked = b"unlinked " + uuid.uuid4().bytes
        documents.create(s, "other", "u.csv", sha(unlinked), len(unlinked), "t/u")

        first = documents.list_by_machine(s, m1.id, limit=1)
        assert len(first.items) == 1 and first.next_cursor
        second = documents.list_by_machine(s, m1.id, cursor=first.next_cursor, limit=1)
        assert {d.id for d in first.items + second.items} == {docs[0].id, docs[1].id}
        assert second.next_cursor is None

        by_plant = documents.list_by_plant(s, p.id)
        assert {d.id for d in by_plant.items} == {d.id for d in docs}
        stored = devices.get(s, devices.list_by_machine(s, m2.id).items[0].id)
        assert stored.source_document_id == docs[2].id and stored.source == "l5x"
    with b() as s:
        with pytest.raises(StoreNotFound):
            documents.list_by_machine(s, m1.id)
        with pytest.raises(StoreNotFound):
            documents.list_by_plant(s, p.id)
