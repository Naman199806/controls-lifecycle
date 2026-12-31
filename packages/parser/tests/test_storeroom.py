from decimal import Decimal
from pathlib import Path

import pytest

from parser import parse_l5x
from parser.inventory.storeroom import (StoreroomParseError, import_storeroom_csv,
                              match_installed_base)

FIX = Path(__file__).parent / "fixtures"
L5X = FIX / "sample_controller.L5X"
BASIC = FIX / "storeroom_basic.csv"


@pytest.fixture(scope="module")
def result():
    return import_storeroom_csv(BASIC)


def test_good_rows_imported(result):
    assert len(result.items) == 6
    it = result.items[0]
    assert (it.catalog_number, it.series, it.raw_catalog_number) == ("1756-IB16", "A", "1756-IB16/A")
    assert it.qty_on_hand == 2 and it.bin_location == "A-01-02" and it.min_qty == 1
    assert it.unit_cost == Decimal("450.00") and it.manufacturer == "Rockwell Automation"
    assert result.items[1].unit_cost == Decimal("1250.50")


def test_mitsubishi_suffix_not_series(result):
    fx = next(i for i in result.items if i.catalog_number.startswith("FX3U"))
    assert fx.series is None and fx.manufacturer == "Mitsubishi Electric"


def test_bad_rows_rejected_not_crashing(result):
    reasons = {r.row_number: r.reason for r in result.rejected}
    assert len(result.rejected) == 5
    assert "missing catalog" in reasons[8]
    assert "not a number" in reasons[9]
    assert "negative" in reasons[10]
    assert "whole number" in reasons[11]
    assert "unit cost" in reasons[12]


def test_alias_detection_and_semicolons():
    res = import_storeroom_csv(FIX / "storeroom_aliases.csv")
    assert res.items[0].catalog_number == "1756-EN2T" and res.items[0].series == "D"
    assert res.items[0].qty_on_hand == 4 and res.items[0].bin_location == "Z-9"


def test_column_map_overrides():
    text = "Item,Count,Shelf\n1756-IB16/A,3,S1\n"
    res = import_storeroom_csv(text, column_map={"catalog_number": "Item", "qty_on_hand": "Count"})
    assert res.items[0].qty_on_hand == 3 and res.items[0].bin_location == "S1"


def test_missing_required_column_raises():
    with pytest.raises(StoreroomParseError):
        import_storeroom_csv("Foo,Bar\n1,2\n")
    with pytest.raises(StoreroomParseError):
        import_storeroom_csv("Part Number,Qty\n1,2\n", column_map={"qty_on_hand": "Nope"})
    with pytest.raises(StoreroomParseError):
        import_storeroom_csv("")


def test_bytes_with_bom():
    res = import_storeroom_csv("﻿Part Number,Qty\n1756-IB16/A,1\n".encode("utf-8"))
    assert res.items[0].qty_on_hand == 1


def _matches():
    devices = parse_l5x(L5X).devices
    items = import_storeroom_csv(BASIC).items
    return {m.device_name: m for m in match_installed_base(devices, items)}


def test_exact_sums_stock_and_bins():
    m = _matches()["DI_Slot2"]
    assert m.match_type == "exact" and m.qty_available == 3
    assert m.bins == ["A-01-02", "B-05-01"]


def test_series_mismatch_is_flagged_never_spare():
    m = _matches()["ENET_1"]          # installed 1756-ENBT/A, stock is /B
    assert m.match_type == "series_mismatch"
    assert m.qty_available == 0 and m.bins == []
    assert m.mismatch_series == ["B"] and m.mismatch_qty == 1 and m.mismatch_bins == ["A-01-03"]


def test_miss_and_zero_stock_are_no_spare():
    ms = _matches()
    assert ms["Filler_VFD"].match_type == "no_spare"   # not stocked
    assert ms["Filler_Line3"].match_type == "no_spare"        # row exists, qty 0
    assert ms["DO_Slot3"].match_type == "exact"


def test_one_match_per_device_in_order():
    devices = parse_l5x(L5X).devices
    out = match_installed_base(devices, import_storeroom_csv(BASIC).items)
    assert [m.device_name for m in out] == [d.name for d in devices]


def test_missing_series_on_one_side_is_not_a_spare():
    items = import_storeroom_csv("Part Number,Qty\n1756-IB16,5\n").items
    dev = next(d for d in parse_l5x(L5X).devices if d.name == "DI_Slot2")
    assert match_installed_base([dev], items)[0].match_type == "series_mismatch"


def test_vendor_conflict_not_matched():
    items = import_storeroom_csv("Part Number,Qty,Mfr\n1756-IB16/A,5,Siemens\n").items
    dev = next(d for d in parse_l5x(L5X).devices if d.name == "DI_Slot2")
    assert match_installed_base([dev], items)[0].match_type == "no_spare"


@pytest.mark.parametrize("text, cost", [("12,50", "12.50"), ("€ 1.234,50", "1234.50"), ("1,250", "1250"),
                                        ("$1,234.50", "1234.50"), ("0,5", "0.5")])
def test_a_decimal_comma_is_not_a_thousand(text, cost):
    from parser.inventory.storeroom import _parse_cost, _parse_int
    assert _parse_cost(text) == Decimal(cost)
    assert _parse_int("2,0", "quantity") == 2 and _parse_int("1,200", "quantity") == 1200
