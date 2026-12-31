"""Parts made while not read (brief 383), on a real Postgres with RLS. Synthetic sample data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from store import StoreNotFound, connections, lines, machines, parts_not_read, plants

T0 = datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


@pytest.fixture
def line(a):
    with a() as s:
        plant = plants.create(s, f"Parts plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, plant.id, "Sample line")
        m = machines.create(s, ln.id, "Sample filler", criticality=2)
        c = connections.create(s, ln.id, "opcua", "opc.tcp://sample-plc:4840")
    return ln.id, m.id, c.id


def _put(a, connection_id, *unread):
    with a() as s:
        connections.replace_derived(s, connection_id, T0, T0 + HOUR, [], [], unread=list(unread))


def _get(a, line_id, start=T0, end=T0 + HOUR, machine_id=None):
    with a() as s:
        return parts_not_read.for_line(s, line_id, start, end, machine_id)


def test_both_roles_of_a_stretch_read_as_one_row_and_a_rebuild_replaces_them(a, line):
    line_id, m, c = line
    end = T0 + timedelta(minutes=12)
    _put(a, c, connections.DerivedUnread(m, "good", T0, end, 40), connections.DerivedUnread(m, "reject", T0, end, 2, True))
    (got,) = _get(a, line_id)
    assert (got.machine_id, got.start, got.end, got.good, got.reject, got.at_least) == (str(m), T0, end, 40, 2, True)
    assert _get(a, line_id, machine_id=uuid.uuid4()) == []
    assert _get(a, line_id, T0 + HOUR, T0 + 2 * HOUR) == []
    _put(a, c, connections.DerivedUnread(m, "good", T0, end, 41))        # the same hours, built again
    assert [(r.good, r.reject) for r in _get(a, line_id)] == [(41, 0)]
    _put(a, c)                                                            # the values arrived late: no gap left
    assert _get(a, line_id) == []


def test_another_tenant_sees_nothing(a, b, line):
    line_id, m, c = line
    _put(a, c, connections.DerivedUnread(m, "good", T0, T0 + timedelta(minutes=12), 40))
    with b() as s:
        with pytest.raises(StoreNotFound):
            parts_not_read.for_line(s, line_id, T0, T0 + HOUR)
