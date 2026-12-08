"""store.documents robot attachments (migration 0018): validation without DB, then real Postgres + RLS."""
from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace

import pytest

from parser import Device
from store import StoreNotFound, devices, documents, lines, machines, plants
from store.errors import StoreInvalidInput

_S = SimpleNamespace(tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), conn=None)


def _doc(s, kind="fanuc_ls", name="PICK.LS"):
    data = f"{kind} {name} {uuid.uuid4()}".encode()
    return documents.create(s, kind, name, hashlib.sha256(data).hexdigest(), len(data), f"t/{uuid.uuid4().hex}")


def _machine(s):
    p = plants.create(s, f"P-{uuid.uuid4().hex[:6]}")
    return machines.create(s, lines.create(s, p.id, "L").id, "Robot cell")


def test_robot_kinds_are_document_kinds():
    assert set(documents.ROBOT_KINDS) <= set(documents.KINDS)
    assert {"fanuc_ls", "abb_rapid"} <= set(devices.DEVICE_SOURCES)


@pytest.mark.parametrize("meta", [[1, 2], "x", None])
def test_attach_rejects_non_object_before_sql(meta):
    with pytest.raises(StoreInvalidInput):
        documents.attach_to_machine(_S, uuid.uuid4(), uuid.uuid4(), meta)


def test_attach_rejects_oversized_metadata(monkeypatch):
    monkeypatch.setattr(documents, "MAX_METADATA_BYTES", 10)
    with pytest.raises(StoreInvalidInput) as e:
        documents.attach_to_machine(_S, uuid.uuid4(), uuid.uuid4(), {"k": "x" * 50})
    assert e.value.details["limit"] == 10


def test_list_rejects_unknown_kind_before_sql():
    with pytest.raises(StoreInvalidInput):
        documents.list_for_machine(_S, uuid.uuid4(), kinds=("exe",))


# --- DB-backed -------------------------------------------------------------------------------

def test_attach_and_list_newest_first(a):
    with a() as s:
        m = _machine(s)
        prog = _doc(s, "fanuc_ls", "PICK.LS")
        alarms = _doc(s, "robot_alarm_csv", "alarms.csv")
        other = _doc(s, "l5x", "x.L5X")
        documents.attach_to_machine(s, prog.id, m.id, {"kind": "fanuc_ls", "programs": [{"name": "PICK"}]})
        documents.attach_to_machine(s, alarms.id, m.id, {"kind": "robot_alarm_csv", "alarm_count": 2})
        documents.attach_to_machine(s, other.id, m.id, {"kind": "l5x"})
        got = documents.list_for_machine(s, m.id)
        assert {d.id for d in got} == {prog.id, alarms.id}  # robot kinds only by default
        assert got[0].created_at >= got[1].created_at
        by_id = {d.id: d for d in got}
        assert by_id[prog.id].metadata["programs"] == [{"name": "PICK"}]
        assert by_id[alarms.id].filename == "alarms.csv"
        assert documents.list_for_machine(s, m.id, kinds=("robot_alarm_csv",))[0].id == alarms.id


def test_attach_replaces_metadata(a):
    with a() as s:
        m = _machine(s)
        d = _doc(s)
        documents.attach_to_machine(s, d.id, m.id, {"v": 1})
        documents.attach_to_machine(s, d.id, m.id, {"v": 2})
        assert documents.list_for_machine(s, m.id)[0].metadata == {"v": 2}


def test_robot_devices_saved_with_robot_source(a):
    with a() as s:
        m = _machine(s)
        d = _doc(s, "abb_rapid", "system.xml")
        ctl = Device(name="R2 controller", catalog_number="IRC5", series=None, raw_catalog_number="IRC5",
                     vendor="ABB", firmware="6.15.02", parent=None, slot=None, address=None, keying=None,
                     is_controller=True)
        (row,) = devices.upsert_from_ingest(s, m.id, d.id, [ctl])
        assert row.source == "abb_rapid" and row.device.vendor == "ABB"


def test_isolated_between_tenants(a, b):
    with a() as s:
        m = _machine(s)
        d = _doc(s)
        documents.attach_to_machine(s, d.id, m.id, {"secret": True})
    with b() as s:
        with pytest.raises(StoreNotFound):
            documents.list_for_machine(s, m.id)
        with pytest.raises(StoreNotFound):
            documents.attach_to_machine(s, d.id, m.id, {})
        mb = _machine(s)
        with pytest.raises(StoreNotFound):  # A's document is invisible to B
            documents.attach_to_machine(s, d.id, mb.id, {})
