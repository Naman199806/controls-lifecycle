"""Write the deliberately ugly synthetic fixtures of brief 118 (run: python tests/fixtures/messy/make_fixtures.py).

All names, numbers and plants are invented. The files look like what plants really export: report titles
above the header, merged cells, mixed date formats, Excel serial dates, mixed downtime units, duplicated rows,
free-text machine names and descriptions, a Windows-1252 semicolon CSV. Nothing here is customer data.

Synthetic line "Line 2" has machines: Robot 4, Robot 5, Filler 1, Conveyor 2.
Report date 2026-12-08. Hand-checked expectations live in the tests that read these files.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---- CMMS export, CSV (US dates, hours by default) ------------------------------------------------------
# Covers 2026-10-05 .. 2026-12-02: about 64 days before the report date, so the baseline note shows.
CMMS_CSV = """\
Work Order History Report,,,,,,,,
Site: Synthetic Foods Plant - Line 2 (fictional),,,,,,,,
Exported 12/08/2026 07:15 by CMMS user,,,,,,,,
,,,,,,,,
WO #,Equip.,Date Reported,Completed,Problem / Description,Fault Code,Down Time,Type,Part Used
10045,Rbt 4,11/30/2026 08:00,11/30/2026 10:00,"SRVO-062 BZAL alarm, replaced batteries",,2 hrs,CM,
10032,ROBOT-04,2026-11-14 06:30,2026-11-14 08:00,srvo 062 battery alarm on rbt,,90 min,BRK,
10011,robot four,46300,46300.0625,Robot 4 BZAL - SRVO062,,1:30,,
10050,Filler 1,"Dec 2, 2026 2:15 PM",12/02/2026 3:00 PM,Comms loss to filler HMI,,45m,CM,
10040,FILLER-01,11/20/2026 9:00,11/20/2026 10:00,lost comms - filler hmi,,1h,EM,
10021,Fillr #1,10/28/2026,10/28/2026,Communication lost filler HMI,,0.5,,
,,,,,,,,
Page 2 of 2,,,,,,,,
WO #,Equip.,Date Reported,Completed,Problem / Description,Fault Code,Down Time,Type,Part Used
10045,Rbt 4,11/30/2026 08:00,11/30/2026 10:00,"SRVO-062 BZAL alarm, replaced batteries",,2 hrs,CM,
10047,Conveyr 2,25-Nov-2026,25-Nov-2026,Drive F004 undervoltage,,2.5 hrs,CM,25B-D010N104
10022,Conv 2 infeed,11/01/2026 13:00,,VFD fault F4 undervoltage,,,CM,
10046,Robot 4,11/21/2026,11/21/2026,PM - robot grease,,0,PM,
10049,Robot 5,TBD,,Teach pendant cracked,,,CM,
10048,RBT5,12/01/2026 07:00,12/01/2026 07:20,Gripper sensor fault,,20 min,CM,
10044,Ghost Wrapper,11/28/2026,11/28/2026,Film break,,15 min,CM,
10039,Ghost Wrapper,11/18/2026,,film broke again,,0.25,CM,
10038,Filler 1,11/05/2026,11/05/2026,Bottle jam at infeed,,a while,CM,
Total work orders: 15,,,,,,,,
"""

# ---- spares sheet, CSV (semicolons, Windows-1252, quantities with units) --------------------------------
SPARES_CSV = """\
STOREROOM STOCK LIST – Main crib;;;;
Printed: 08.12.2026;;;;
;;;;
Mfr Part #;Description;Qty On Hand;Bin;Manufacturer
1756-l61 ;ControlLogix CPU;1 ea;A-01-01;Rockwell Automation
1756 IB16/A;16pt DC input card °;2;A-01-02;Rockwell Automation
1756-ENBT/A;Ethernet bridge;0;A-02-01;Rockwell Automation
25B-D010N104;PowerFlex 525 drive;-;B-01-01;Rockwell Automation
SRV-BATT;Robot battery pack;four;C-03;Synthetic Robotics
1756-ENBT/A;Ethernet bridge;0;A-02-01;Rockwell Automation
;;;;
Total lines: 6;;;;
"""


def write_xlsx_cmms(path: Path) -> None:
    """SAP-like export: merged title, merged equipment cells, datetime / serial / dd.mm.yyyy dates, minutes."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    ws.append(["PM order list - Line 2 (synthetic)"])
    ws.merge_cells("A1:H1")
    ws.append([])
    ws.append(["Order", "Equipment", "Created on", "Malfunction end", "Description", "Damage code",
               "Breakdown dur. (min)", "Order type"])
    rows = [
        # equipment merged down rows 4-6 ("Robot 04")
        (4000101, "Robot 04", datetime(2026, 11, 30, 8, 0), datetime(2026, 11, 30, 9, 0), "Comms loss to robot",
         "COMMLOSS", 60, "PM01"),
        (4000102, None, 46310.25, 46310.3125, "comm lost to rbt", "commloss", "1h 30m", "PM01"),
        (4000103, None, "02.10.2026 06:00", "02.10.2026 07:00", "Comms loss", "COMM-LOSS", 60, "PM01"),
        (4000104, "Filler 1", "01.08.2026", "01.08.2026", "Comms loss filler", "COMMLOSS", 120, "PM01"),
        (4000105, "Filler 1", "13.11.2026 10:00", "13.11.2026 10:30", "Lube", None, 0, "PM02"),
    ]
    for r in rows:
        ws.append(list(r))
    ws.merge_cells("B4:B6")
    ws.append(list(rows[0]))           # a duplicated row (row 9)
    ws.cell(row=5, column=3).number_format = "General"   # the serial stays a number, as Excel leaves it
    wb.save(path)


def write_xlsx_spares(path: Path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Stock"
    ws.append(["Spares - Line 2", None, None])
    ws.merge_cells("A1:C1")
    ws.append(["Catalog #", "Qty", "Location"])
    ws.append(["1756-L61", 1, "A1"])
    ws.append(["1756-ENBT/A", None, "A2"])
    ws.append(["20G1ANC022JN0NNNNN", "1 pc", "B4"])
    wb.save(path)


def main() -> None:
    (HERE / "cmms_export_ugly.csv").write_bytes(CMMS_CSV.encode("utf-8"))
    (HERE / "spares_ugly.csv").write_bytes(SPARES_CSV.encode("cp1252"))
    write_xlsx_cmms(HERE / "cmms_export_ugly.xlsx")
    write_xlsx_spares(HERE / "spares_ugly.xlsx")


if __name__ == "__main__":
    main()
