"""Spares per line (brief 198) against a real Postgres with RLS. Skipped without a DB."""
from __future__ import annotations

import uuid

import pytest

from store import lines, machines, plants
from store import spares_book as sb
from store.errors import StoreInvalidInput, StoreNotFound


def a_line(s, name="Capper"):
    p = plants.create(s, f"Plant {uuid.uuid4().hex[:6]}")
    ln = lines.create(s, p.id, name)
    return p, ln


def test_bom_add_merges_duplicates_and_keeps_series_apart(a):
    with a() as s:
        _, ln = a_line(s)
        m = machines.create(s, ln.id, "Capper", criticality=5)
        one = sb.bom_add(s, m.id, "1756-L61/B", vendor="Rockwell Automation", qty_installed=1, critical=True)
        again = sb.bom_add(s, m.id, "1756-l61/b", qty_installed=2)
        other = sb.bom_add(s, m.id, "1756-L61/A")
        assert again.id == one.id and again.qty_installed == 3 and again.critical
        assert other.id != one.id
        assert [p.series for p in sb.bom_list(s, m.id)][0] == "B"  # critical first
        up = sb.bom_update(s, one.id, qty_installed=4, critical=False)
        assert (up.qty_installed, up.critical) == (4, False)
        sb.bom_remove(s, other.id)
        with pytest.raises(StoreNotFound):
            sb.bom_remove(s, other.id)
        with pytest.raises(StoreInvalidInput):
            sb.bom_add(s, m.id, "  ")
        with pytest.raises(StoreInvalidInput):
            sb.bom_add(s, m.id, "X1", qty_installed=0)


def test_where_used_lists_every_machine_and_line(a):
    with a() as s:
        p, l1 = a_line(s, "Line 1")
        l2 = lines.create(s, p.id, "Line 2")
        m1, m2 = machines.create(s, l1.id, "M1"), machines.create(s, l2.id, "M2")
        sb.bom_add(s, m1.id, "6ES7 214-1AG40-0XB0", critical=True)
        sb.bom_add(s, m2.id, "6ES7 214-1AG40-0XB0", qty_installed=2)
        used = sb.where_used(s, "6ES7 214-1AG40-0XB0", plant_id=p.id)
        assert {(u.line_name, u.machine_name, u.qty_installed) for u in used} == {("Line 1", "M1", 1), ("Line 2", "M2", 2)}
        assert sb.where_used(s, "NOT-USED") == []


def test_stock_count_import_and_ledger(a):
    with a() as s:
        p, _ = a_line(s)
        st = sb.stock_set(s, p.id, "1756-L61/B", on_hand=2, min_qty=1, max_qty=4, bin="A-3", unit_cost="1200.50", lead_time_days=60)
        assert (st.on_hand, st.reserved, st.bin) == (2, 0, "A-3")
        st = sb.stock_set(s, p.id, "1756-L61/B", on_hand=5)
        assert st.on_hand == 5 and st.min_qty == 1 and st.max_qty == 4  # untouched fields stay
        with pytest.raises(StoreInvalidInput):
            sb.stock_set(s, p.id, "1756-L61/B", max_qty=0)
        written, rejected = sb.stock_import(s, p.id, [
            {"catalog_number": "A-1", "on_hand": "3", "min_qty": "2", "max_qty": "6", "bin": "B1"},
            {"catalog_number": "", "on_hand": 1},
            {"catalog_number": "A-2", "on_hand": "-4"},
            {"catalog_number": "A-3", "on_hand": "x"}])
        assert written == 1 and [r["row"] for r in rejected] == [2, 3, 4]
        assert len(sb.stock_list(s, p.id)) == 2
        kinds = [m.kind for m in sb.movements(s, st.id)]
        assert kinds == ["count", "count"] and sb.movements(s, st.id)[0].delta == 3


def test_reserve_release_and_consume_on_close(a):
    with a() as s:
        p, _ = a_line(s)
        st = sb.stock_set(s, p.id, "BRG-1", on_hand=3)
        r1 = sb.reserve(s, st.id, "WO-1", 2)
        assert sb.stock_get(s, st.id).reserved == 2 and sb.stock_get(s, st.id).on_hand == 3
        with pytest.raises(StoreInvalidInput) as e:
            sb.reserve(s, st.id, "WO-2", 2)  # only 1 left
        assert "only 1 available" in str(e.value)
        r2 = sb.reserve(s, st.id, "WO-2", 1)
        assert sb.release(s, r2.id).status == "released"
        with pytest.raises(StoreInvalidInput):
            sb.release(s, r2.id)
        assert sb.stock_get(s, st.id).reserved == 2
        used = sb.close_order(s, "WO-1")
        assert [u.status for u in used] == ["consumed"] and r1.id == used[0].id
        after = sb.stock_get(s, st.id)
        assert (after.on_hand, after.reserved) == (1, 0)
        assert sb.close_order(s, "WO-1") == []  # closing twice takes nothing more
        assert sb.stock_get(s, st.id).on_hand == 1
        assert [r.status for r in sb.reservations_for_order(s, "WO-1")] == ["consumed"]
        assert [m.kind for m in sb.movements(s, st.id)][:2] == ["consume", "release"]


def test_line_parts_carry_criticality_and_unknown_lifecycle(a):
    with a() as s:
        _, ln = a_line(s)
        m = machines.create(s, ln.id, "Press", criticality=4)
        sb.bom_add(s, m.id, "Z-1", critical=True)
        sb.bom_add(s, m.id, "Z-2", critical=False)
        crit = sb.line_parts(s, ln.id)
        assert [(r.catalog_number, r.criticality, r.lifecycle_status) for r in crit] == [("Z-1", 4, "unknown")]
        assert len(sb.line_parts(s, ln.id, critical_only=False)) == 2


def test_rls_hides_other_tenants(a, b):
    with a() as s:
        p, ln = a_line(s)
        m = machines.create(s, ln.id, "M")
        part = sb.bom_add(s, m.id, "SECRET-1")
        st = sb.stock_set(s, p.id, "SECRET-1", on_hand=1)
    with b() as s:
        with pytest.raises(StoreNotFound):
            sb.bom_list(s, m.id)
        with pytest.raises(StoreNotFound):
            sb.stock_get(s, st.id)
        with pytest.raises(StoreNotFound):
            sb.bom_remove(s, part.id)
        with pytest.raises(StoreNotFound):
            sb.reserve(s, st.id, "WO-X", 1)
