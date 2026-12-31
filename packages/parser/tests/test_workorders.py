"""CMMS work-order CSV import: format detection, normalisation, bad-row reporting."""
from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser import normalize_catalog_number
from parser.core.errors import AppError
from parser.workorders import (
    GENERIC_FIELDS, MAX_ROWS, WorkOrder, WorkOrderLimitError, WorkOrderParseError, detect_format,
    import_work_orders_csv,
)

FIX = Path(__file__).parent / "fixtures"


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def by_id(result):
    return {o.external_id: o for o in result.orders}


def reasons(result):
    return {r.row_number: r.reason for r in result.rejected}


# ---- detection ----------------------------------------------------------------------------

@pytest.mark.parametrize("headers,expected", [
    (["WONUM", "DESCRIPTION", "ASSETNUM", "WORKTYPE", "REPORTDATE"], "maximo"),
    (["Order", "Order Type", "Equipment", "Created on"], "sap_pm"),
    (["Order", "Order Type", "Functional Location", "Created on"], "sap_pm"),
    (["Work Order Code", "Asset", "Maintenance Type", "Date Created"], "fiix"),
    (["Ticket", "Opened", "Machine"], None),
    ([], None),
])
def test_detect_format(headers, expected):
    assert detect_format(headers) == expected


# ---- Maximo -------------------------------------------------------------------------------

def test_maximo_rows_normalised():
    r = import_work_orders_csv(FIX / "workorders_maximo.csv")
    assert r.format == "maximo"
    o = by_id(r)
    wo = o["WO-1001"]
    assert isinstance(wo, WorkOrder)
    assert wo.opened_at == utc(2025, 3, 4, 8, 15) and wo.closed_at == utc(2025, 3, 4, 11, 15)
    assert wo.asset_ref == "PRESS-LINE-01"
    assert (wo.part_ref, wo.part_series) == normalize_catalog_number("1756-ENBT/A")
    assert wo.raw_part_ref == "1756-ENBT/A"
    assert wo.failure_code == "COMMLOSS" and wo.downtime_minutes == 180 and wo.type == "corrective"
    assert wo.source_row == 2
    assert o["WO-1002"].type == "preventive" and o["WO-1002"].part_ref is None
    assert o["WO-1003"].type == "corrective"  # EM = emergency
    assert o["WO-1003"].opened_at == utc(2025, 3, 18, 14, 40)
    assert o["WO-1003"].downtime_minutes == 210
    assert o["WO-1007"].opened_at == utc(2025, 7, 1, 6, 0)


def test_maximo_bad_rows_reported_with_row_and_reason():
    r = import_work_orders_csv(FIX / "workorders_maximo.csv")
    rs = reasons(r)
    assert set(rs) == {5, 6, 7, 8}
    assert "open date" in rs[5]
    assert "before" in rs[6]
    assert "downtime" in rs[7] and "negative" in rs[7]
    assert "duplicate" in rs[8] and "row 2" in rs[8]
    assert r.rejected[0].raw["WONUM"] == "WO-1004"
    # nothing silently dropped: every data row is either an order or a rejection
    assert len(r.orders) + len(r.rejected) == r.total_rows == 8


# ---- SAP PM -------------------------------------------------------------------------------

def test_sap_iw39_semicolon_day_first_decimal_comma():
    r = import_work_orders_csv(FIX / "workorders_sap_iw39.csv")
    assert r.format == "sap_pm"
    o = by_id(r)
    assert o["4000123"].opened_at == utc(2025, 2, 14)
    assert o["4000123"].downtime_minutes == 150
    assert o["4000123"].type == "corrective" and o["4000124"].type == "preventive"
    assert o["4000123"].asset_ref == "FILLER-2"
    assert o["4000123"].part_ref == normalize_catalog_number("6SL3210-1KE21-3UF1")[0]
    assert o["4000123"].failure_code == "D017"
    assert "date" in reasons(r)[4]


# ---- Fiix ---------------------------------------------------------------------------------

def test_fiix():
    r = import_work_orders_csv(FIX / "workorders_fiix.csv")
    assert r.format == "fiix"
    o = by_id(r)
    assert o["WO#00412"].downtime_minutes == 45 and o["WO#00412"].opened_at == utc(2025, 4, 22)
    assert o["WO#00413"].type == "inspection" and o["WO#00413"].downtime_minutes is None
    assert "downtime" in reasons(r)[4]


# ---- generic + mapping --------------------------------------------------------------------

GENERIC_MAP = {"external_id": "Ticket", "opened_at": "Opened", "closed_at": "Closed",
               "asset_ref": "Machine", "part_ref": "Part", "description": "Notes", "type": "Kind",
               "downtime_minutes": "Minutes down"}


def test_generic_requires_mapping():
    with pytest.raises(WorkOrderParseError) as e:
        import_work_orders_csv(FIX / "workorders_generic.csv")
    assert e.value.code == "PARSER_WORKORDERS_INVALID"
    assert "column mapping" in str(e.value)
    assert e.value.details["headers"] == ["Ticket", "Opened", "Closed", "Machine", "Part", "Notes", "Kind",
                                          "Minutes down"]


def test_generic_with_mapping():
    r = import_work_orders_csv(FIX / "workorders_generic.csv", column_map=GENERIC_MAP)
    assert r.format == "generic"
    o = by_id(r)
    assert o["T-1"].downtime_minutes == 45 and o["T-1"].type == "corrective"
    assert o["T-2"].closed_at is None and o["T-2"].type == "other" and o["T-2"].part_ref is None
    assert "asset" in reasons(r)[4] and "part" in reasons(r)[4]
    assert r.column_map["external_id"] == "Ticket"


def test_generic_downtime_hours_field():
    text = "id,open,asset,hrs\nA,2025-01-01,M1,1.25\n"
    r = import_work_orders_csv(text, column_map={"external_id": "id", "opened_at": "open",
                                                 "asset_ref": "asset", "downtime_hours": "hrs"})
    assert r.orders[0].downtime_minutes == 75


def test_generic_mapping_errors():
    with pytest.raises(WorkOrderParseError, match="not found"):
        import_work_orders_csv(FIX / "workorders_generic.csv", column_map={**GENERIC_MAP, "asset_ref": "Nope"})
    with pytest.raises(WorkOrderParseError, match="unknown field"):
        import_work_orders_csv(FIX / "workorders_generic.csv", column_map={**GENERIC_MAP, "colour": "Notes"})
    with pytest.raises(WorkOrderParseError, match="external_id"):
        m = dict(GENERIC_MAP)
        del m["external_id"]
        import_work_orders_csv(FIX / "workorders_generic.csv", column_map=m)
    assert {"external_id", "opened_at", "asset_ref", "part_ref", "downtime_hours"} <= set(GENERIC_FIELDS)


def test_mapping_overrides_a_detected_format():
    r = import_work_orders_csv(FIX / "workorders_maximo.csv", column_map={"asset_ref": "LOCATION"})
    assert r.format == "maximo" and by_id(r)["WO-1001"].asset_ref == "BLDG2"


def test_explicit_format_must_fit():
    with pytest.raises(WorkOrderParseError, match="sap_pm"):
        import_work_orders_csv(FIX / "workorders_maximo.csv", format="sap_pm")
    with pytest.raises(WorkOrderParseError, match="unknown format"):
        import_work_orders_csv(FIX / "workorders_maximo.csv", format="excel")


def test_slash_dates_are_read_as_the_whole_column_says():
    cmap = {"external_id": "id", "opened_at": "open", "asset_ref": "asset"}
    r = import_work_orders_csv("id,open,asset\nA,25/03/2025,M1\nB,03/04/2025,M1\n", column_map=cmap)
    assert by_id(r)["A"].opened_at == utc(2025, 3, 25) and by_id(r)["B"].opened_at == utc(2025, 4, 3)
    mixed = "id,open,asset\nA,25/03/2025,M1\nB,03/25/2025,M1\n"
    r2 = import_work_orders_csv(mixed, column_map=cmap)
    assert "day_first" in reasons(r2)[2] and by_id(r2)["B"].opened_at == utc(2025, 3, 25)


def test_timezone_offsets_become_utc():
    text = "id,open,asset\nA,2025-03-04T10:00:00+02:00,M1\n"
    r = import_work_orders_csv(text, column_map={"external_id": "id", "opened_at": "open", "asset_ref": "asset"})
    assert r.orders[0].opened_at == utc(2025, 3, 4, 8)


# ---- input handling -----------------------------------------------------------------------

def test_bytes_text_and_path_agree():
    p = FIX / "workorders_fiix.csv"
    a = import_work_orders_csv(p)
    b = import_work_orders_csv(p.read_bytes())
    c = import_work_orders_csv(p.read_text(encoding="utf-8"))
    assert a.orders == b.orders == c.orders


def test_bom_and_cp1252():
    raw = "WONUM,ASSETNUM,REPORTDATE,DESCRIPTION\nW1,Presse,2025-01-01,Lüfter defekt\n"
    assert import_work_orders_csv(("﻿" + raw).encode("utf-8")).orders[0].description == "Lüfter defekt"
    assert import_work_orders_csv(raw.encode("cp1252")).orders[0].description == "Lüfter defekt"


@pytest.mark.parametrize("text", ["", "   \n"])
def test_empty_file(text):
    with pytest.raises(WorkOrderParseError, match="empty"):
        import_work_orders_csv(text)


def test_blank_rows_skipped_not_rejected():
    text = "WONUM,ASSETNUM,REPORTDATE\nW1,P,2025-01-01\n,,\nW2,P,2025-01-02\n"
    r = import_work_orders_csv(text)
    assert [o.source_row for o in r.orders] == [2, 4] and r.rejected == []


def test_row_limit():
    rows = "".join(f"W{i},P,2025-01-01\n" for i in range(11))
    with pytest.raises(WorkOrderLimitError) as e:
        import_work_orders_csv("WONUM,ASSETNUM,REPORTDATE\n" + rows, max_rows=10)
    assert e.value.code == "PARSER_WORKORDERS_INVALID" and e.value.details == {"max_rows": 10}
    assert isinstance(e.value, AppError) and MAX_ROWS >= 10_000


def test_preview_rows_kept_raw():
    r = import_work_orders_csv(FIX / "workorders_maximo.csv")
    assert r.headers[0] == "WONUM"
    assert r.preview(3) == [
        {"row_number": 2, **{h: v for h, v in r.raw_rows[0][1].items()}},
        {"row_number": 3, **{h: v for h, v in r.raw_rows[1][1].items()}},
        {"row_number": 4, **{h: v for h, v in r.raw_rows[2][1].items()}},
    ]
    assert len(r.preview(20)) == 8


def test_deterministic():
    a = import_work_orders_csv(FIX / "workorders_maximo.csv")
    b = import_work_orders_csv(FIX / "workorders_maximo.csv")
    assert a.orders == b.orders and a.rejected == b.rejected


def test_preview_csv_needs_no_mapping():
    from parser.workorders import preview_csv
    headers, rows = preview_csv(FIX / "workorders_generic.csv", n=2)
    assert headers[0] == "Ticket"
    assert rows == [
        {"row_number": 2, "Ticket": "T-1", "Opened": "2025-01-10", "Closed": "2025-01-10", "Machine": "Press Line 1",
         "Part": "1756-ENBT", "Notes": "Swapped comms card", "Kind": "repair", "Minutes down": "45"},
        {"row_number": 3, "Ticket": "T-2", "Opened": "2025-02-11", "Closed": "", "Machine": "Packer 3",
         "Part": "", "Notes": "Belt tension", "Kind": "", "Minutes down": "0"},
    ]
