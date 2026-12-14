"""Coverage, reorder math and reserve rules for spares per line (brief 198)."""
from api.spares_logic import (
    LinePart, StockLevel, available, is_low, line_coverage, part_key, reorder_csv, reorder_qty, reserve_check,
)


def lp(cat, machine="M1", crit=3, status="active", series=None, qty=1, src=None):
    return LinePart(key=part_key(cat, series), catalog_number=cat, vendor="Rockwell Automation", machine_id=machine,
                    machine_name=machine, qty_installed=qty, criticality=crit, lifecycle_status=status,
                    lifecycle_source_url=src)


def test_available_never_negative():
    assert available(5, 2) == 3
    assert available(1, 4) == 0


def test_low_only_when_min_set_and_available_below_it():
    assert not is_low(0, 0, 0)
    assert is_low(2, 0, 3)
    assert not is_low(3, 0, 3)
    assert is_low(3, 1, 3)  # a reservation takes it below minimum


def test_reorder_reaches_max_else_min():
    assert reorder_qty(1, 0, 3, 8) == 7
    assert reorder_qty(1, 0, 3, None) == 2
    assert reorder_qty(5, 0, 3, 8) == 0
    assert reorder_qty(3, 2, 3, 6) == 5  # available 1


def test_coverage_counts_covered_and_lists_gaps_by_risk():
    parts = [lp("A", crit=2), lp("B", crit=5), lp("C", crit=5, status="discontinued", src="https://v.example/n"),
             lp("D", crit=3)]
    stock = {part_key("A", None): StockLevel(on_hand=2), part_key("B", None): StockLevel(on_hand=0, lead_time_days=30),
             part_key("D", None): StockLevel(on_hand=1, min_qty=2)}
    c = line_coverage(parts, stock)
    assert (c.covered, c.total) == (1, 4)
    assert [g.catalog_number for g in c.gaps] == ["C", "B", "D"]  # crit 5 discontinued, crit 5, crit 3
    assert any("https://v.example/n" in r for r in c.gaps[0].reasons)
    assert "A machine" in " ".join(c.gaps[1].reasons)
    assert c.gaps[2].have == 1 and c.gaps[2].needed == 2


def test_other_series_is_not_cover():
    c = line_coverage([lp("1756-L61", series="B")], {part_key("1756-L61", "A"): StockLevel(on_hand=3)})
    assert c.covered == 0 and c.gaps[0].reasons[0].startswith("not in the storeroom")


def test_same_part_on_two_machines_counts_once():
    c = line_coverage([lp("A", machine="M1"), lp("A", machine="M2", qty=2)], {})
    assert c.total == 1 and c.gaps[0].machines == ["M1", "M2"] and c.gaps[0].installed == 3


def test_reserved_stock_does_not_cover():
    c = line_coverage([lp("A")], {part_key("A", None): StockLevel(on_hand=1, reserved=1)})
    assert c.covered == 0


def test_reserve_check():
    assert reserve_check(3, 1, 2) is None
    assert "only 2 available" in reserve_check(3, 1, 3)
    assert reserve_check(3, 0, 0)


def test_reorder_csv_neutralises_formulas():
    out = reorder_csv([{"catalog_number": "=cmd()", "on_hand": 1}])
    assert "'=cmd()" in out and out.startswith("catalog_number,")
