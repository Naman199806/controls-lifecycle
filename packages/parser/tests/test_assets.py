"""Asset register import (brief 64): format detection, normalisation, bad rows, XLSX, limits."""
from __future__ import annotations

import io
from pathlib import Path

import pytest

from parser.assets import (
    GENERIC_FIELDS, AssetLimitError, AssetParseError, AssetRow, detect_format, import_assets, preview_assets,
    suggest_mapping,
)

FIX = Path(__file__).parent / "fixtures"
GENERIC_MAP = {"external_id": "Tag", "description": "What", "manufacturer": "Brand", "model": "Type",
               "location": "Area", "criticality": "Crit"}


def headers_of(name: str) -> list[str]:
    first = (FIX / name).read_text(encoding="utf-8").splitlines()[0]
    return first.split(";" if ";" in first else ",")


@pytest.mark.parametrize("name,fmt", [
    ("assets_maximo.csv", "maximo"), ("assets_sap_ie05.csv", "sap_pm"), ("assets_fiix.csv", "fiix"),
    ("assets_generic.csv", None),
])
def test_detect_format_from_headers(name, fmt):
    assert detect_format(headers_of(name)) == fmt


def test_work_order_exports_are_not_mistaken_for_asset_registers():
    for name in ("workorders_maximo.csv", "workorders_sap_iw39.csv", "workorders_fiix.csv"):
        assert detect_format(headers_of(name)) is None, name


def test_maximo_rows_normalised_and_bad_rows_reported():
    r = import_assets(FIX / "assets_maximo.csv")
    assert r.format == "maximo" and r.total_rows == 8
    assert [a.external_id for a in r.assets] == ["CMP-001", "CMP-002", "RB-10", "RB-10-CTRL", "GA-7"]
    first = r.assets[0]
    assert first == AssetRow(external_id="CMP-001", description="Air compressor 1", manufacturer_raw="Atlas Copco",
                             model_raw="GA37", serial="API123456", location="UTIL-AIR", parent=None,
                             criticality=4, install_year=2015, category_raw="Compressor", source_row=2)
    assert r.assets[3].parent == "RB-10" and r.assets[3].install_year == 2019
    reasons = {x.row_number: x.reason for x in r.rejected}
    assert set(reasons) == {7, 8, 9}
    assert "missing asset id" in reasons[7]
    assert "criticality" in reasons[8] and "'9'" in reasons[8]
    assert "duplicate asset id 'CMP-001'" in reasons[9] and "row 2" in reasons[9]
    assert r.total_rows == len(r.assets) + len(r.rejected)


def test_sap_semicolon_day_first_and_abc_indicator():
    r = import_assets(FIX / "assets_sap_ie05.csv")
    assert r.format == "sap_pm"
    by_id = {a.external_id: a for a in r.assets}
    assert set(by_id) == {"10004711", "10004712", "10004713"}
    assert by_id["10004711"].criticality == 5 and by_id["10004711"].location == "DE01-H2-UTIL"
    assert by_id["10004713"].parent == "10004712" and by_id["10004713"].install_year == 2018
    assert by_id["10004713"].criticality == 3
    assert [(x.row_number, "1949" in x.reason) for x in r.rejected] == [(5, True)]


def test_fiix_words_for_priority():
    r = import_assets(FIX / "assets_fiix.csv")
    assert r.format == "fiix" and len(r.assets) == 3 and not r.rejected
    assert [a.criticality for a in r.assets] == [5, 3, 1]
    assert r.assets[1].parent == "FX-100" and r.assets[0].category_raw == "Packaging"


def test_generic_needs_a_mapping_then_reads_with_it():
    with pytest.raises(AssetParseError) as e:
        import_assets(FIX / "assets_generic.csv")
    assert e.value.code == "PARSER_ASSETS_INVALID" and "Tag" in e.value.details["headers"]
    r = import_assets(FIX / "assets_generic.csv", column_map=GENERIC_MAP)
    assert r.format == "generic" and [a.external_id for a in r.assets] == ["T-1", "T-2"]
    assert r.rejected[0].row_number == 4 and "nothing describes" in r.rejected[0].reason


def test_suggest_mapping_for_generic_headers():
    m = suggest_mapping(["Tag", "What", "Brand", "Type", "Area", "Crit", "Serial #", "Year"])
    assert m["external_id"] == "Tag" and m["manufacturer"] == "Brand" and m["model"] == "Type"
    assert m["location"] == "Area" and m["criticality"] == "Crit" and m["serial"] == "Serial #"
    assert m["install_year"] == "Year"
    assert set(m) <= set(GENERIC_FIELDS)


def test_mapping_errors_are_clear():
    with pytest.raises(AssetParseError, match="unknown field"):
        import_assets(FIX / "assets_generic.csv", column_map={"colour": "Tag"})
    with pytest.raises(AssetParseError, match="not found"):
        import_assets(FIX / "assets_generic.csv", column_map={"external_id": "Nope"})
    with pytest.raises(AssetParseError, match="external_id"):
        import_assets(FIX / "assets_generic.csv", column_map={"description": "What"})
    with pytest.raises(AssetParseError, match="headers do not look like"):
        import_assets(FIX / "assets_generic.csv", format="maximo")
    with pytest.raises(AssetParseError, match="unknown format"):
        import_assets(FIX / "assets_generic.csv", format="excel")


def test_mapping_overrides_a_detected_profile():
    r = import_assets(FIX / "assets_maximo.csv", column_map={"description": "ASSETTYPE"})
    assert r.assets[0].description == "Compressor" and r.column_map["description"] == "ASSETTYPE"


def test_preview_first_rows_as_read():
    headers, rows = preview_assets((FIX / "assets_maximo.csv").read_bytes(), 3)
    assert headers[0] == "ASSETNUM" and len(rows) == 3
    assert rows[0]["row_number"] == 2 and rows[1]["DESCRIPTION"] == "ATLAS GA37 COMP #2"


def test_empty_and_headerless_files():
    with pytest.raises(AssetParseError, match="empty"):
        import_assets(b"")
    with pytest.raises(AssetParseError, match="empty"):
        preview_assets(b"   \n")


def test_row_limit():
    csv = "ASSETNUM,DESCRIPTION,MANUFACTURER\n" + "".join(f"A{i},Pump {i},Grundfos\n" for i in range(11))
    with pytest.raises(AssetLimitError) as e:
        import_assets(csv.encode(), max_rows=10)
    assert e.value.details == {"max_rows": 10} and e.value.code == "PARSER_ASSETS_INVALID"


def test_own_parent_is_a_bad_row():
    csv = "ASSETNUM,DESCRIPTION,PARENT,MANUFACTURER\nA1,Pump,A1,Grundfos\n"
    r = import_assets(csv.encode())
    assert not r.assets and "its own parent" in r.rejected[0].reason


def test_install_year_formats():
    csv = ("ASSETNUM,DESCRIPTION,INSTALLDATE,MANUFACTURER\n"
           "A1,x,2019-06-30T00:00:00,Acme\nA2,x,6/30/2019,Acme\nA3,x,2019,Acme\nA4,x,next year,Acme\n")
    r = import_assets(csv.encode())
    assert [a.install_year for a in r.assets] == [2019, 2019, 2019]
    assert r.rejected[0].row_number == 5 and "install year" in r.rejected[0].reason


def test_xls_binary_is_refused_with_advice():
    with pytest.raises(AssetParseError, match="xlsx"):
        import_assets(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)


def test_xlsx_first_sheet_is_read():
    openpyxl = pytest.importorskip("openpyxl")
    from datetime import datetime

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ASSETNUM", "DESCRIPTION", "MANUFACTURER", "MODELNUM", "INSTALLDATE", "PRIORITY"])
    ws.append(["X-1", "Chiller 1", "Trane", "CGAM 052", datetime(2011, 4, 2), 3])
    ws.append([None, None, None, None, None, None])
    ws.append(["X-2", "Hoist", "Demag", None, 2020, 2.0])
    buf = io.BytesIO()
    wb.save(buf)
    r = import_assets(buf.getvalue())
    assert r.format == "maximo" and [a.external_id for a in r.assets] == ["X-1", "X-2"]
    assert r.assets[0].install_year == 2011 and r.assets[0].criticality == 3
    assert r.assets[1].install_year == 2020 and r.assets[1].criticality == 2 and r.assets[1].source_row == 4
    headers, rows = preview_assets(buf.getvalue())
    assert headers[0] == "ASSETNUM" and rows[0]["MODELNUM"] == "CGAM 052"
