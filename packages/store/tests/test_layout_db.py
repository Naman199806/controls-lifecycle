"""Brief 307 on a real Postgres: layout versions, publish, restore and row-level security. Synthetic data."""
from __future__ import annotations

import uuid
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import layout, lines, machines, plants
from store.errors import StoreDraftChanged, StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def box(x, y, w=1000, d=1000):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


@pytest.fixture
def line(a):
    with a() as s:
        plant = plants.create(s, f"Layout plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, plant.id, "Layout line")
        ms = [machines.create(s, ln.id, n).id for n in ("Filler", "Capper")]
    return ln.id, ms


def drawing(ms, **kw):
    one, two = uuid.uuid4(), uuid.uuid4()
    return layout.Drawing(
        width_mm=10000, depth_mm=5000, note=kw.pop("note", "first"),
        items=[layout.Item(one, "machine", box(0, 0), machine_id=ms[0], height_mm=2000, z=1),
               layout.Item(two, "machine", box(3000, 0), machine_id=ms[1], rotation_deg=90, z=2, locked=True)],
        links=[layout.Link(uuid.uuid4(), one, two, "product", 40, [[1000, 500], [3000, 500]])], **kw)


def test_save_publish_restore(a, line, tenants):
    line_id, ms = line
    with a() as s:
        assert layout.current(s, line_id) is None
        v1 = layout.save_draft(s, line_id, drawing(ms))
        assert (v1.info.version, v1.info.status, v1.info.current) == (1, "draft", False)
        assert v1.info.created_by == tenants[0].user_id and v1.info.created_at
        assert [i.machine_name for i in v1.drawing.items] == ["Filler", "Capper"]
        assert v1.drawing.items[1].rotation_deg == 90 and v1.drawing.links[0].buffer_units == 40
        assert [i.locked for i in v1.drawing.items] == [False, True]                # kept as saved (brief 350)
        assert layout.current(s, line_id) is None                                   # a draft is not current
        p1 = layout.publish(s, line_id, 1)
        assert p1.info.current and p1.info.published_by == tenants[0].user_id
        layout.save_draft(s, line_id, drawing(ms, note="second"))
        assert layout.current(s, line_id).info.version == 1
        layout.publish(s, line_id, 2)
        assert layout.current(s, line_id).drawing.note == "second"
        with pytest.raises(StoreInvalidTransition):
            layout.publish(s, line_id, 1)
    with a() as s:
        v3 = layout.restore(s, line_id, 1)
        assert (v3.info.version, v3.info.restored_from, v3.info.status) == (3, 1, "draft")
        assert v3.drawing.items == p1.drawing.items and v3.drawing.links == p1.drawing.links
        assert layout.current(s, line_id).info.version == 2
        assert layout.publish(s, line_id, 3).info.current
        with pytest.raises(StoreNotFound):
            layout.restore(s, line_id, 99)


def test_the_latest_published_is_current_not_the_highest_number(a, line):
    line_id, ms = line
    with a() as s:
        layout.save_draft(s, line_id, drawing(ms))
        layout.save_draft(s, line_id, drawing(ms))
        layout.publish(s, line_id, 2)
        layout.publish(s, line_id, 1)
        assert layout.current(s, line_id).info.version == 1


def test_versions_page_newest_first(a, line):
    line_id, ms = line
    with a() as s:
        for _ in range(3):
            layout.save_draft(s, line_id, drawing(ms))
        first = layout.list_versions(s, line_id, limit=2)
        assert [v.version for v in first.items] == [3, 2] and first.next_cursor
        rest = layout.list_versions(s, line_id, cursor=first.next_cursor, limit=2)
        assert [v.version for v in rest.items] == [1] and rest.next_cursor is None


def test_restore_drops_a_machine_that_left(a, line):
    line_id, ms = line
    with a() as s:
        layout.save_draft(s, line_id, drawing(ms))
        s.conn.execute(text("delete from machine where id = :m"), {"m": ms[1]})
        again = layout.restore(s, line_id, 1)
        assert [i.machine_id for i in again.drawing.items] == [ms[0], None]


def test_background_document_and_machines_must_be_your_own(a, b, line):
    line_id, ms = line
    with b() as s:
        other = lines.create(s, plants.create(s, "B plant").id, "B line")
        theirs = machines.create(s, other.id, "Their machine").id
        their_doc = s.conn.execute(text("insert into document (tenant_id, kind, storage_path) "
                                        "values (:t, 'other', 'b/plan.svg') returning id"), {"t": s.tenant_id}).scalar_one()
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            layout.save_draft(s, line_id, drawing([ms[0], theirs]))
        with pytest.raises(StoreNotFound):
            layout.save_draft(s, line_id, drawing(ms, background=layout.Background(their_doc)))
        mine = s.conn.execute(text("insert into document (tenant_id, kind, storage_path) "
                                   "values (:t, 'other', 'a/plan.svg') returning id"), {"t": s.tenant_id}).scalar_one()
        bg = layout.Background(mine, 10, 20, 90, 25.4)
        assert layout.save_draft(s, line_id, drawing(ms, background=bg)).drawing.background == bg


def test_row_level_security(a, b, line):
    line_id, ms = line
    with a() as s:
        d = drawing(ms)
        layout.save_draft(s, line_id, d)
        layout.publish(s, line_id, 1)
        row = s.conn.execute(text("select id from line_layout where line_id = :l"), {"l": line_id}).scalar_one()
    with b() as s:
        for call in (lambda: layout.current(s, line_id), lambda: layout.get(s, line_id, 1),
                     lambda: layout.list_versions(s, line_id), lambda: layout.publish(s, line_id, 1),
                     lambda: layout.restore(s, line_id, 1),
                     lambda: layout.save_draft(s, line_id, replace(d, items=[], links=[]))):
            with pytest.raises(StoreNotFound):
                call()
        for table in ("line_layout", "layout_item", "layout_link"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0, table
    # tenant B cannot hang a row under tenant A's layout, even knowing its id
    with pytest.raises(DBAPIError):
        with b() as s:
            s.conn.execute(text("insert into layout_item (layout_id, id, tenant_id, kind, footprint) "
                                "values (:l, :id, :t, 'zone', '[]')"), {"l": row, "id": uuid.uuid4(), "t": s.tenant_id})


def test_a_save_over_a_draft_that_moved_on_is_refused(a, line, tenants):
    """Brief 324: two tabs, or two people: the second save must not silently win."""
    line_id, ms = line
    with a() as s:
        v1 = layout.save_draft(s, line_id, drawing(ms), seen=(0, 0))
        assert (v1.info.version, v1.info.revision) == (1, 1)
        with pytest.raises(StoreDraftChanged):
            layout.save_draft(s, line_id, drawing(ms), seen=(0, 0))              # someone saved the first one already
        assert layout.update_draft(s, line_id, 1, drawing(ms, note="tab one"), revision=1).info.revision == 2
        with pytest.raises(StoreDraftChanged):
            layout.update_draft(s, line_id, 1, drawing(ms, note="tab two"), revision=1)
        with pytest.raises(StoreDraftChanged):
            layout.save_draft(s, line_id, drawing(ms), seen=(1, 1))
        assert layout.get(s, line_id, 1).drawing.note == "tab one"
        assert layout.save_draft(s, line_id, drawing(ms), seen=(1, 2)).info.version == 2   # keep mine
        newest = layout.list_versions(s, line_id, limit=1).items[0]
        assert (newest.version, newest.revision, newest.created_by) == (2, 1, tenants[0].user_id)


def test_areas_are_kept_with_who_and_when(a, b, line, tenants):
    """Brief 340."""
    line_id, ms = line
    wanted = [{"id": "a1", "name": "Filling", "machine_ids": [str(ms[0])]},
              {"id": "a2", "name": "Capping", "machine_ids": [str(ms[1])]}]
    with a() as s:
        assert layout.areas(s, line_id) == layout.Areas()
        saved = layout.save_areas(s, line_id, wanted)
        assert saved.areas == wanted and saved.approved_at
        for bad in ([wanted[0], {**wanted[1], "machine_ids": [str(ms[0])]}], [wanted[0], {**wanted[1], "id": "a1"}],
                    [{**wanted[0], "machine_ids": [str(uuid.uuid4())]}]):
            with pytest.raises(StoreInvalidInput):
                layout.save_areas(s, line_id, bad)
        assert layout.areas(s, line_id).areas == wanted
    with b() as s:
        with pytest.raises(StoreNotFound):
            layout.areas(s, line_id)
        assert s.conn.execute(text("select count(*) from line_area")).scalar_one() == 0
    with a() as s:
        assert layout.save_areas(s, line_id, []) == layout.Areas()
