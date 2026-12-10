"""E2E (brief 146): CMMS without a live connection are a file. For Maximo, SAP PM, UpKeep, Limble and
eMaint, the export the setup screen asks for (Settings > Integrations > <vendor>) is recognised by the upload:
the right entity, every required field mapped, rows parsed. Synthetic files, typical headers of each
system's list export (layouts vary by version and site configuration: the setup screen says so).
"""
from __future__ import annotations

import pytest

from parser.migration import SOURCES, detect_entity, detect_mapping, parse_source, read_headers

FILE_ONLY = ("maximo", "sap_pm", "upkeep", "limble", "emaint")
LIVE = ("maintainx", "fiix")

EXPORTS: dict[str, dict[str, str]] = {
    "maximo": {
        "assets": "ASSETNUM,DESCRIPTION,MANUFACTURER,MODELNUM,SERIALNUM,LOCATION,SITEID,PRIORITY\n"
                  "FL-100,Filler 1,Krones,Modulfill,KR-1,LINE2,LAKE,1\n",
        "work_orders": "WONUM,DESCRIPTION,ASSETNUM,WORKTYPE,REPORTDATE,ACTFINISH\n"
                       "1001,Filler valve leak,FL-100,CM,2026-11-02 06:10,2026-11-02 07:00\n",
    },
    "sap_pm": {
        "assets": "Equipment,Description of technical object,Manufacturer,Model number,ManufSerialNo.,Functional Loc.\n"
                  "10000001,Labeller 2,Krones,Ergomatic,KR-77,LAKE-L2\n",
        "work_orders": "Order,Order Type,Description,Equipment,Created on,Actual finish\n"
                       "4000123,PM01,Labeller glue pump,10000001,02.11.2026,02.11.2026\n",
    },
    "upkeep": {
        "assets": "ID,Asset Name,Make,Model,Serial Number,Location,Category\n"
                  "A-9,Case packer,Douglas,Contour,DG-4,Line 2,Packaging\n",
        "work_orders": "Work Order ID,Title,Asset,Created Date,Completed Date\n"
                       "WO-55,Case packer jam,Case packer,2026-11-03,2026-11-03\n",
    },
    "limble": {
        "assets": "Asset ID,Asset Name,Location\n7,Palletiser,Line 2\n",
        "work_orders": "Task ID,Task Name,Asset Name,Created Date,Completed Date\n"
                       "301,Palletiser fault,Palletiser,2026-11-04,2026-11-04\n",
    },
    "emaint": {
        "assets": "Asset ID,Description,Location\nCONV-3,Conveyor 3,Line 2\n",
        "work_orders": "WO Number,Request Date,Complete Date,Asset ID,Work Type\n"
                       "88001,2026-11-05,2026-11-05,CONV-3,Corrective\n",
    },
}


def test_every_file_only_vendor_is_a_source_without_a_live_connection():
    for key in FILE_ONLY:
        src = SOURCES[key]
        assert src.api_sync is None and "file_export" in src.methods, key
        assert "never" in src.never.lower() or "write" in src.never.lower()
    for key in LIVE:
        assert SOURCES[key].api_sync == key                    # the two live, read-only connections


@pytest.mark.parametrize("vendor", FILE_ONLY)
@pytest.mark.parametrize("entity", ["assets", "work_orders"])
def test_the_export_the_setup_screen_asks_for_is_recognised(vendor, entity):
    data = EXPORTS[vendor][entity].encode("utf-8")
    headers = read_headers(data)
    assert detect_entity(vendor, headers) == entity
    m = detect_mapping(vendor, entity, headers)
    assert m.missing == [], f"{vendor} {entity}: required fields not found in {headers}"
    parsed = parse_source(entity, data, format=m.importer_format, column_map=m.column_map)
    assert parsed.total_rows == 1 and len(parsed.records) == 1 and parsed.rejected == [], parsed.rejected
