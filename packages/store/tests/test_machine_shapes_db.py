"""Machine shape repository (brief 338) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest

from store import lines, machines, plants
from store import machine_shapes as ms
from store.errors import StoreInvalidInput, StoreNotFound


def line(s):
    return lines.create(s, plants.create(s, f"Shape plant {uuid.uuid4().hex[:6]}").id, "Line 1")


def test_a_line_lists_its_machines_and_keeps_who_chose(a):
    with a() as s:
        one, other = line(s), line(s)
        belt = machines.create(s, one.id, "Infeed", category="conveyor")
        filler = machines.create(s, one.id, "Filler")
        machines.create(s, other.id, "Elsewhere")

        rows = {r.machine_id: r for r in ms.list_line(s, filler.id)}
        assert set(rows) == {belt.id, filler.id}
        assert (rows[belt.id].category, rows[belt.id].shape, rows[belt.id].set_at) == ("conveyor", None, None)

        got = ms.set_shape(s, filler.id, "tank", fallback_name="lee@example.com")
        assert got.shape == "tank" and got.set_at and got.set_by_name == "lee@example.com"
        got = ms.set_shape(s, filler.id, None, fallback_name="lee@example.com")
        assert got.shape is None and got.set_at
        with pytest.raises(StoreInvalidInput):
            ms.set_shape(s, filler.id, "spaceship", fallback_name=None)


def test_another_tenant_sees_nothing_and_cannot_choose(a, b):
    with a() as s:
        m = machines.create(s, line(s).id, "Filler")
        ms.set_shape(s, m.id, "filler", fallback_name=None)
    with b() as s:
        with pytest.raises(StoreNotFound):
            ms.list_line(s, m.id)
        with pytest.raises(StoreNotFound):
            ms.set_shape(s, m.id, "tank", fallback_name=None)
