"""Each ugly fixture read as it is (brief 118): no cleanup asked of the plant.

Fixtures: ``tests/fixtures/messy`` at the repo root (synthetic, written by ``make_fixtures.py``). Every
expected value below was checked by hand against the file.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser import match_installed_base, parse_l5x
from parser.messy import (
    MAX_BYTES, MessyLimitError, MessyParseError, read_messy_spares, read_messy_work_orders, work_type,
)

ROOT = Path(__file__).resolve().parents[4]
FIX = ROOT / "tests" / "fixtures" / "messy"
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
UTC = timezone.utc


def _read(name: str) -> bytes:
    return (FIX / name).read_bytes()


# ---- CMMS export, CSV -----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def csv_orders():
    return read_messy_work_orders(_read("cmms_export_ugly.csv"), "cmms_export_ugly.csv")


def test_csv_header_found_below_the_report_title(csv_orders):
    w = csv_orders
    assert (w.file_type, w.header_row) == ("csv", 5)
    assert w.columns == {"external_id": "WO #", "asset": "Equip.", "opened_at": "Date Reported",
                         "closed_at": "Completed", "description": "Problem / Description", "failure_code": "Fault Code",
                         "downtime": "Down Time", "type": "Type", "part": "Part Used"}
    assert w.missing_fields == []


def test_csv_junk_and_duplicates_are_skipped_and_counted(csv_orders):
    w = csv_orders
    # rows 1-4: title, site, exported-by, blank; 13: "Page 2 of 2"; 14: header again; 24: "Total ..."
    assert w.junk_rows == [1, 2, 3, 4, 13, 14, 24]
    assert w.duplicate_rows == [15]                      # WO 10045 printed twice across the page break
    assert [o.external_id for o in w.orders].count("10045") == 1


def test_csv_rows_kept_with_their_source_row(csv_orders):
    w = csv_orders
    assert [o.source_row for o in w.orders] == [6, 7, 8, 9, 10, 11, 16, 17, 18, 20, 21, 22, 23]
    assert w.rows_read == 14 and len(w.orders) == 13
    # the only row left out has no date; the bad downtime keeps its row
    assert [(i.source_row, i.field, i.kept) for i in w.issues] == [(19, "opened_at", False), (23, "downtime", True)]


def test_csv_mixed_dates(csv_orders):
    by = {o.external_id: o for o in csv_orders.orders}
    assert csv_orders.date_order == "month_first"
    assert by["10045"].opened_at == datetime(2026, 11, 30, 8, 0, tzinfo=UTC)          # 11/30/2026 08:00
    assert by["10032"].opened_at == datetime(2026, 11, 14, 6, 30, tzinfo=UTC)         # ISO
    assert by["10011"].opened_at == datetime(2026, 10, 5, tzinfo=UTC)                 # Excel serial 46300
    assert by["10011"].closed_at == datetime(2026, 10, 5, 1, 30, tzinfo=UTC)          # 46300.0625
    assert by["10050"].opened_at == datetime(2026, 12, 2, 14, 15, tzinfo=UTC)         # "Dec 2, 2026 2:15 PM"
    assert by["10047"].opened_at == datetime(2026, 11, 25, tzinfo=UTC)                # 25-Nov-2026
    assert csv_orders.date_rules == {"excel_serial": 2, "iso": 2, "month_first": 17, "month_name": 3}


def test_csv_mixed_downtime_units(csv_orders):
    by = {o.external_id: o.downtime_minutes for o in csv_orders.orders}
    assert by["10045"] == 120      # 2 hrs
    assert by["10032"] == 90       # 90 min
    assert by["10011"] == 90       # 1:30
    assert by["10050"] == 45       # 45m
    assert by["10040"] == 60       # 1h
    assert by["10021"] == 30       # 0.5 in an hours column
    assert by["10022"] is None     # blank
    assert by["10038"] is None     # "a while": listed, not guessed
    assert csv_orders.downtime_unit == "hours"


def test_csv_types_and_parts(csv_orders):
    by = {o.external_id: o for o in csv_orders.orders}
    assert by["10046"].type == "preventive" and not by["10046"].is_failure
    assert by["10011"].type == "corrective"              # no type, description is not a PM
    assert csv_orders.type_rule_rows == 2
    assert by["10047"].part_refs == ("25B-D010N104",)
    assert by["10045"].asset == "Rbt 4" and by["10011"].asset == "robot four"


# ---- CMMS export, XLSX (SAP-like) ------------------------------------------------------------------------

def test_xlsx_merged_cells_serials_and_day_first():
    w = read_messy_work_orders(_read("cmms_export_ugly.xlsx"), "cmms_export_ugly.xlsx")
    assert (w.file_type, w.sheet, w.header_row) == ("xlsx", "Orders", 3)
    assert w.merged_cells == 9                           # title across A1:H1 (7) + Robot 04 down B4:B6 (2)
    assert [o.asset for o in w.orders] == ["Robot 04", "Robot 04", "Robot 04", "Filler 1", "Filler 1"]
    assert w.duplicate_rows == [9] and w.junk_rows == [1, 2]
    assert w.date_order == "day_first"
    by = {o.external_id: o for o in w.orders}
    assert by["4000101"].opened_at == datetime(2026, 11, 30, 8, 0, tzinfo=UTC)        # a real datetime cell
    assert by["4000102"].opened_at == datetime(2026, 10, 15, 6, 0, tzinfo=UTC)        # serial 46310.25
    assert by["4000103"].opened_at == datetime(2026, 10, 2, 6, 0, tzinfo=UTC)         # 02.10.2026 06:00
    assert by["4000102"].downtime_minutes == 90 and by["4000101"].downtime_minutes == 60   # "1h 30m" / 60 min
    assert w.downtime_unit == "minutes"
    assert [o.type for o in w.orders] == ["corrective"] * 4 + ["preventive"]          # SAP PM01 / PM02
    assert by["4000103"].failure_code == "COMM-LOSS"


def test_work_type_rules():
    assert work_type("CM", None) == ("corrective", False)
    assert work_type("PM02", None) == ("preventive", False)
    assert work_type("Inspection", None) == ("inspection", False)
    assert work_type("Project", None) == ("other", False)
    assert work_type(None, "Weekly PM lube") == ("preventive", True)
    assert work_type(None, "Safety check") == ("inspection", True)
    assert work_type(None, "Jam") == ("corrective", True)


# ---- spares sheets ---------------------------------------------------------------------------------------

def test_spares_csv_semicolons_cp1252_and_units():
    s = read_messy_spares(_read("spares_ugly.csv"), "spares_ugly.csv",
                          installed=["1756-L61", "1756-ENBT", "1756-IB16", "1756-OB16E"])
    assert (s.header_row, s.junk_rows, s.duplicate_rows) == (4, [1, 2, 3, 12], [10])
    assert [(i.source_row, i.catalog_number, i.series, i.qty_on_hand, i.rule) for i in s.items] == [
        (5, "1756-L61", None, 1, "exact"),          # "1756-l61 " / "1 ea"
        (6, "1756-IB16", "A", 2, "loose"),          # "1756 IB16/A": a space instead of a dash
        (7, "1756-ENBT", "A", 0, "exact"),
        (8, "25B-D010N104", None, None, "exact"),   # "-": unknown, never zero
        (9, "SRV-BATT", None, 4, "exact"),          # "four"
    ]
    assert s.items[1].description == "16pt DC input card °"     # Windows-1252 text read right
    assert s.summary()["unknown_qty"] == 1 and s.summary()["loose_matches"] == 1


def test_spares_xlsx_merged_title():
    s = read_messy_spares(_read("spares_ugly.xlsx"), "spares_ugly.xlsx")
    assert (s.sheet, s.header_row, s.merged_cells) == ("Stock", 2, 2)
    assert [(i.catalog_number, i.qty_on_hand) for i in s.items] == [("1756-L61", 1), ("1756-ENBT", None),
                                                                    ("20G1ANC022JN0NNNNN", 1)]
    assert s.missing_fields == ["description", "manufacturer"]


def test_messy_spares_feed_the_existing_spare_matcher():
    plc = parse_l5x(L5X.read_bytes())
    s = read_messy_spares(_read("spares_ugly.csv"), "spares_ugly.csv",
                          installed=[d.catalog_number for d in plc.devices])
    got = {d.catalog_number: m.match_type for d, m in zip(plc.devices, match_installed_base(plc.devices,
                                                                                           s.storeroom_items()))}
    assert got["1756-L61"] == "exact"            # the CPU has a spare
    assert got["1756-IB16"] == "exact"           # found despite "1756 IB16/A"
    assert got["1756-ENBT"] != "exact"           # zero on the shelf: no spare


# ---- refusals are clean ----------------------------------------------------------------------------------

def test_no_header_no_date_column_old_xls_and_limits():
    with pytest.raises(MessyParseError):
        read_messy_work_orders(b"just,some,numbers\n1,2,3\n", "x.csv")
    with pytest.raises(MessyParseError) as e:
        read_messy_work_orders(b"WO,Asset,Description,Type\n1,Robot 4,jam,CM\n", "x.csv")
    assert "date column" in str(e.value)
    with pytest.raises(MessyParseError) as e:
        read_messy_work_orders(b"\xd0\xcf\x11\xe0" + b"\0" * 100, "old.xls")
    assert ".xls" in str(e.value)
    with pytest.raises(MessyParseError):
        read_messy_work_orders(b"PK\x03\x04 broken zip", "x.xlsx")
    with pytest.raises(MessyParseError):
        read_messy_work_orders(b"   \n", "empty.csv")
    with pytest.raises(MessyLimitError) as e:
        read_messy_work_orders(b"x" * (MAX_BYTES + 1), "big.csv")
    assert e.value.code == "PARSER_WORKORDERS_INVALID" and e.value.details["limit_bytes"] == MAX_BYTES
    with pytest.raises(MessyParseError) as e:
        read_messy_spares(b"Qty,Bin,Description\n1,A,x\n", "s.csv")
    assert e.value.code == "PARSER_STOREROOM_INVALID"
    with pytest.raises(MessyParseError) as e:
        read_messy_spares(b"no,header,here\n1,2,3\n", "s.csv")
    assert e.value.code == "PARSER_STOREROOM_INVALID"


def test_same_bytes_same_result():
    a = read_messy_work_orders(_read("cmms_export_ugly.csv"), "a.csv")
    b = read_messy_work_orders(io.BytesIO(_read("cmms_export_ugly.csv")).getvalue(), "a.csv")
    assert a.orders == b.orders and a.summary() == b.summary()
