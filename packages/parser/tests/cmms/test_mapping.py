"""CMMS JSON -> AssetResult / WorkOrderResult, the same records a file import produces."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from parser.assets import plan_assets
from parser.cmms import FiixClient, MaintainXClient, to_asset_result, to_work_order_result
from parser.cmms.base import CmmsSnapshot
from parser.cmms.testing import RecordedTransport

FIX = Path(__file__).parent / "fixtures"
UTC = timezone.utc


def mx_snap(since=None):
    return MaintainXClient("k", RecordedTransport(FIX / "maintainx_recorded.json")).snapshot(since)


def fx_snap(since=None):
    c = FiixClient("acme.macmms.com", "a", "b", "c", RecordedTransport(FIX / "fiix_recorded.json"), page_size=2)
    return c.snapshot(since)


def test_maintainx_assets_map_to_asset_rows():
    r = to_asset_result(mx_snap())
    assert r.format == "maintainx" and r.total_rows == 4
    assert [a.external_id for a in r.assets] == ["9001", "9002", "9003"]
    assert [(x.row_number, x.reason) for x in r.rejected] == [(4, "missing asset id")]
    packer, plc, comp = r.assets
    assert (packer.description, packer.manufacturer_raw, packer.model_raw, packer.serial) == \
        ("Case packer 1", "Bosch", "CUT 120", "BP-1")
    assert (packer.location, packer.criticality, packer.install_year, packer.category_raw) == \
        ("Packaging hall", 5, 2017, "Packaging")
    assert (plc.parent, plc.manufacturer_raw, plc.criticality) == ("9001", "Allen-Bradley", 5)
    assert comp.location == "Utilities" and comp.source_row == 3
    assert comp.criticality == 3                                 # criticalityId 2 -> label "Normal"


def test_mapped_assets_plan_like_a_file_import():
    plans = plan_assets(to_asset_result(mx_snap()).assets)
    plc = next(p for p in plans if p.row.external_id == "9002")
    assert plc.manufacturer == "Rockwell Automation"        # full vendor name from the alias table
    assert plc.parent_external_id == "9001" and plc.line_name == "Packaging hall"


def test_incremental_assets_include_changed_and_their_ancestors_only():
    snap = mx_snap(since={"assets": "2026-11-21T00:00:00Z"})
    r = to_asset_result(snap)
    # 9002 changed; its parent 9001 comes along so the parent link is kept; 9003 is unchanged.
    # The id-less record has an updatedAt after the cursor, so it is reported as rejected again.
    assert [a.external_id for a in r.assets] == ["9001", "9002"]
    assert [x.reason for x in r.rejected] == ["missing asset id"]
    assert [a.source_row for a in r.assets] == [1, 2]
    assert len(to_asset_result(snap, changed_only=False).assets) == 3


def test_maintainx_work_orders_map_with_asset_names_and_parts():
    r = to_work_order_result(mx_snap())
    assert r.format == "maintainx" and r.total_rows == 4
    assert [(x.row_number, x.reason) for x in r.rejected] == [
        (3, "no asset or part reference to match on"), (4, "close date is before open date")]
    first, second = r.orders
    # asset from the expanded `asset` object, part number from the part's vendor part number, type from
    # `type: REACTIVE` (no category), failure code from a custom field.
    assert (first.external_id, first.asset_ref, first.raw_part_ref, first.part_ref, first.type) == \
        ("30001", "Case packer 1 PLC", "1769-PA4", "1769-PA4", "corrective")
    assert first.failure_code == "PWR"
    assert first.opened_at == datetime(2026, 11, 22, 6, 15, tzinfo=UTC)
    assert first.closed_at == datetime(2026, 11, 22, 7, 0, tzinfo=UTC) and first.is_failure
    assert (second.asset_ref, second.type, second.closed_at) == ("Air compressor 2", "inspection", None)


def test_fiix_assets_use_the_record_code_like_a_fiix_csv():
    r = to_asset_result(fx_snap())
    assert r.format == "fiix"
    assert [a.external_id for a in r.assets] == ["FX-100", "FX-101"]
    assert [x.reason for x in r.rejected] == ["missing asset code"]
    packer, cam = r.assets
    assert (packer.description, packer.manufacturer_raw, packer.location, packer.criticality, packer.category_raw) == \
        ("Packaging line 1 case packer", "Bosch", "Line 1", 5, "Packaging")
    assert cam.parent == "FX-100" and cam.location == "Packaging hall"      # no location: its site


def test_fiix_work_orders_join_assets_and_types():
    r = to_work_order_result(fx_snap())
    # Types by the fixed system code (3 corrective, 1 preventive), whatever the tenant renamed them to.
    assert [(o.external_id, o.asset_ref, o.type) for o in r.orders] == [
        ("WO#00412", "Packaging line 1 case packer", "corrective"),
        ("WO#00413", "Vision inspection camera", "preventive")]
    assert r.orders[0].opened_at == datetime(2026, 11, 22, 6, 15, tzinfo=UTC)


def test_fiix_incremental_assets_use_int_updated():
    r = to_asset_result(fx_snap(since={"assets": "2026-11-21T00:00:00Z"}))
    assert [a.external_id for a in r.assets] == ["FX-100", "FX-101"]          # FX-101 changed; its parent comes along


def test_odd_values_do_not_crash_mapping():
    snap = CmmsSnapshot(kind="maintainx", assets=[{"id": 1, "name": "Pump", "model": {"weird": 1}, "criticality": "??",
                                                  "extraFields": "not a dict", "assetTypes": "x"}],
                        work_orders=[{"id": 2, "assetId": 1, "createdAt": "yesterday"},
                                     {"id": 3, "assetId": 1, "createdAt": 1764396000000, "parts": "nope",
                                      "categories": None}])
    a = to_asset_result(snap)
    assert (a.assets[0].description, a.assets[0].model_raw, a.assets[0].criticality) == ("Pump", None, None)
    w = to_work_order_result(snap)
    assert [x.reason for x in w.rejected] == ["missing or unreadable open date"]
    assert w.orders[0].asset_ref == "Pump" and w.orders[0].type == "other"
