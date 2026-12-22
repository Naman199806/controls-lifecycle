"""Machine 3D model repository (brief 314) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest

from store import lines, machines, plants
from store import machine_models as mm
from store.errors import StoreNotFound

LODS = [{"ref": "models/x/a-lod0.glb", "bytes": 10, "triangles": 2, "sha256": "ab"}]


def machine(s):
    tag = uuid.uuid4().hex[:6]
    line = lines.create(s, plants.create(s, f"Model plant {tag}").id, "Line 1")
    return machines.create(s, line.id, f"Filler {tag}")


def upload(s, machine_id, sha="aaa", name="SAMPLE.step"):
    mm.set_upload(s, machine_id, file_name=name, source_ref=f"models/{machine_id}/{sha}.step", sha256=sha, size=9)


def test_upload_convert_and_replace(a):
    with a() as s:
        m = machine(s)
        upload(s, m.id)
        mm.set_job(s, m.id, "job-1")
        got = mm.get(s, m.id)
        assert (got.state, got.job_id, got.lods) == ("queued", "job-1", [])
        assert mm.record_ready(s, m.id, "aaa", lods=LODS, size_mm=[1.0, 2.0, 3.0])
        got = mm.get(s, m.id)
        assert got.state == "ready" and got.lods == LODS and got.size_mm == [1.0, 2.0, 3.0] and got.built_at

        upload(s, m.id, sha="bbb", name="new.step")          # the old picture stays while the new one converts
        got = mm.get(s, m.id)
        assert (got.state, got.file_name, got.job_id, got.lods) == ("queued", "new.step", None, LODS)
        assert not mm.record_ready(s, m.id, "aaa", lods=[], size_mm=[])       # a stale job changes nothing
        assert not mm.record_failed(s, m.id, "aaa", code="X", message="stale")
        assert mm.record_failed(s, m.id, "bbb", code="CAD_MODEL_UNREADABLE", message="No surfaces")
        got = mm.get(s, m.id)
        assert (got.state, got.error_code, got.lods) == ("failed", "CAD_MODEL_UNREADABLE", LODS)
        assert [x.machine_id for x in mm.list_all(s)].count(m.id) == 1

        assert got.turn_deg == 0
        mm.set_turn(s, m.id, 270)
        upload(s, m.id, sha="ccc")                            # a replacement keeps the direction
        assert mm.get(s, m.id).turn_deg == 270

        mm.delete(s, m.id)
        with pytest.raises(StoreNotFound):
            mm.get(s, m.id)
        with pytest.raises(StoreNotFound):
            mm.delete(s, m.id)


def test_another_tenant_sees_nothing_and_cannot_attach(a, b):
    with a() as s:
        m = machine(s)
        upload(s, m.id)
    with b() as s:
        assert m.id not in [x.machine_id for x in mm.list_all(s)]
        with pytest.raises(StoreNotFound):
            mm.get(s, m.id)
        with pytest.raises(StoreNotFound):
            upload(s, m.id)
        with pytest.raises(StoreNotFound):
            mm.set_turn(s, m.id, 90)
