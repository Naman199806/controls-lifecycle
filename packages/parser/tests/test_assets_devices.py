"""Brief 329: PLC and drive rows of an asset register are parts of a machine, not machines."""
from __future__ import annotations

from parser.assets import device_rows, import_assets

REGISTER = b"""ASSETNUM,DESCRIPTION,MANUFACTURER,MODEL,LOCATION,PRIORITY
JL3-FIL-01,Rotary filler 40 valve,Krones,Modulfill VFS,LINE3,1
JL3-FIL-PLC,Filler PLC ControlLogix L83E,Allen-Bradley,1756-L83E,LINE3,1
JL3-CAP-01,Capper 12 head,Zalkin,CA12,LINE3,1
JL3-CAP-PLC,Capper PLC iQ-R,Mitsubishi Electric,R08CPU,LINE3,2
JL3-VFD-INF,Infeed conveyor VFD,Allen-Bradley,25B-D010N104,LINE3,3
JL3-DRV-09,Variable frequency drive for blower,Allen-Bradley,25B-D4P0N104,LINE3,3
JL3-GBX-01,Conveyor drive gearbox,SEW,R47,LINE3,3
"""


def found():
    return {d.external_id: d for d in device_rows(import_assets(REGISTER).assets)}


def test_plc_and_drive_rows_are_found_and_machines_are_not():
    assert sorted(found()) == ["JL3-CAP-PLC", "JL3-DRV-09", "JL3-FIL-PLC", "JL3-VFD-INF"]


def test_the_suggested_machine_shares_the_asset_number_group():
    got = found()
    assert got["JL3-FIL-PLC"].suggested_parent == "JL3-FIL-01"
    assert got["JL3-CAP-PLC"].suggested_parent == "JL3-CAP-01"


def test_nothing_is_suggested_when_the_register_does_not_say():
    assert found()["JL3-VFD-INF"].suggested_parent is None


def test_the_registers_own_parent_column_wins():
    data = (b"ASSETNUM,DESCRIPTION,MODEL,LOCATION,PARENT\n"
            b"M1,Capper,CA12,L1,\nM2,Filler,X,L1,\nM2-PLC,Capper PLC,R08CPU,L1,M2\n")
    (d,) = device_rows(import_assets(data).assets)
    assert d.suggested_parent == "M2"
