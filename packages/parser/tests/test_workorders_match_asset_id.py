"""Brief 325: a plant's work orders name assets by their CMMS asset ID; the asset register import kept that ID."""
from __future__ import annotations

from datetime import datetime

from parser.workorders import MachineCandidate, WorkOrder, match_work_orders

FILLER = MachineCandidate(id="m1", name="Rotary filler 40 valve", asset_id="JL3-FIL-01")
CAPPER = MachineCandidate(id="m2", name="Capper 12 head", asset_id="JL3-CAP-01")


def order(asset: str) -> WorkOrder:
    return WorkOrder(external_id="WO-1", opened_at=datetime(2026, 11, 2), closed_at=None, asset_ref=asset, part_ref=None,
                     description=None, failure_code=None, downtime_minutes=None, type="corrective", source_row=2)


def match(asset: str, *machines):
    return match_work_orders([order(asset)], machines, [])[0]


def test_the_asset_id_finds_the_machine():
    got = match(" jl3-fil-01 ", FILLER, CAPPER)
    assert (got.machine_id, got.machine_method, got.machine_score) == ("m1", "exact", 1.0)
    assert "asset ID" in got.reason


def test_an_asset_id_on_two_machines_is_never_guessed():
    twin = MachineCandidate(id="m3", name="Spare filler", asset_id="JL3-FIL-01")
    got = match("JL3-FIL-01", FILLER, twin)
    assert got.machine_id is None and "2 machines" in got.reason


def test_names_still_match_when_no_machine_has_that_id():
    assert match("Capper 12 head", FILLER, CAPPER).machine_id == "m2"
