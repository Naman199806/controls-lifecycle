"""Write the synthetic "any table" fixtures of brief 145 (run: python tests/fixtures/tables/make_fixtures.py).

All names, numbers and plants are invented. The files look like what plants really keep when there is no
CMMS stop log: an Excel downtime sheet with a report title and merged two-row headers, a SQL Server query
result saved as CSV (and the same pasted from SSMS "results to text"), an MES shift report with subtotal and
total rows, and a Spanish stop log (semicolon CSV, Windows-1252, day-first dates, decimal commas).

Synthetic line "Line 3" has machines: Filler 1, Capper 2, Labeler 3, Case Packer 4.
Hand-checked expectations live in the tests that read these files (packages/rules/tests/test_table_mapping.py,
packages/parser/tests/tables/test_tables.py, tests/e2e/test_table_import.py).
"""
from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---- 1. Excel downtime sheet, merged headers ---------------------------------------------------------
# Row 1: title merged A1:I1. Row 2: blank. Row 3: group headers ("Stop" merged over C3:D3, the others merged
# down over rows 3-4). Row 4: sub headers. Data from row 5. Times are Excel times next to a date column.
# Expected (hand-checked): rows 5-11 hold 7 stops; row 8 is a duplicate of row 6; row 7 has no end but a
# duration; row 9 crosses midnight (23:40 -> 00:25); row 10 has no end and no duration (an open stop);
# row 12 is blank; row 13 is the totals row. Sheet "Notes" has no table; "By machine" is a small summary.
DOWNTIME_ROWS = [
    # date, machine, start, end, duration, reason, action taken, shift, operator
    (date(2026, 11, 2), "Filler 1", time(6, 10), time(6, 40), "30 min", "E-102 bowl low level",
     "Refilled bowl, reset level probe", "A", "J. Ortiz"),
    (date(2026, 11, 2), "Capper 2", time(9, 5), time(10, 35), "1:30", "Cap chute jam",
     "Cleared chute, adjusted guide rail", "A", "K. Lee"),
    (date(2026, 11, 3), "Labeler 3", time(14, 0), None, "1.5 h", "Label web break",
     "Re-threaded web", "B", "M. Diaz"),
    (date(2026, 11, 2), "Capper 2", time(9, 5), time(10, 35), "1:30", "Cap chute jam",
     "Cleared chute, adjusted guide rail", "A", "K. Lee"),                    # row 8: duplicate of row 6
    (date(2026, 11, 4), "Case Packer 4", time(23, 40), time(0, 25), None, "Glue gun fault",
     "Replaced nozzle", "C", "P. Shah"),                                     # crosses midnight
    (date(2026, 11, 5), "Filler 1", time(7, 15), None, None, "E-102 bowl low level", None, "A", "J. Ortiz"),
    (date(2026, 11, 6), "Capper 2", time(11, 0), time(11, 20), "20 min", "Cap chute jam",
     "Cleared chute", "B", "K. Lee"),
]


def _downtime_xlsx(path: Path) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Line 3 stops"
    ws["A1"] = "Downtime log - Line 3 (synthetic plant)"
    ws.merge_cells("A1:I1")
    groups = ["Date", "Machine", "Stop", None, "Duration", "Reason", "Action taken", "Shift", "Operator"]
    subs = [None, None, "Start", "End", None, None, None, None, None]
    for i, g in enumerate(groups, start=1):
        if g:
            ws.cell(row=3, column=i, value=g)
    for i, s in enumerate(subs, start=1):
        if s:
            ws.cell(row=4, column=i, value=s)
    ws.merge_cells("C3:D3")
    for col in "ABEFGHI":
        ws.merge_cells(f"{col}3:{col}4")
    r = 5
    for row in DOWNTIME_ROWS:
        for i, v in enumerate(row, start=1):
            ws.cell(row=r, column=i, value=v)
        r += 1
    ws.cell(row=r + 1, column=1, value="Total")                                # blank row r, totals row r+1
    ws.cell(row=r + 1, column=5, value="5 h 05 min")
    notes = wb.create_sheet("Notes")
    notes["A1"] = "Fill one row per stop. Ask the shift lead if unsure."
    summary = wb.create_sheet("By machine")
    for rr in (("Machine", "Stops", "Minutes"), ("Filler 1", 2, 30), ("Capper 2", 2, 110), ("Labeler 3", 1, 90),
               ("Case Packer 4", 1, 45)):
        summary.append(rr)
    wb.save(path)


# ---- 2. SQL Server query result saved as CSV ---------------------------------------------------------
# What "Save Results As..." writes from SSMS: ISO timestamps with milliseconds, NULL for empty, durations in
# seconds. Row 6 has NULL end and NULL duration (an open stop); row 8 is a duplicate of row 3.
SQL_CSV = """\
StopID,EquipmentName,StartTime,EndTime,DurationSec,StopCode,StopReason,ShiftCode,EnteredBy
1001,FILLER_01,2026-11-02 06:10:00.000,2026-11-02 06:40:00.000,1800,E102,Bowl low level,A,dash
1002,CAPPER_02,2026-11-02 09:05:00.000,2026-11-02 10:35:00.000,5400,J17,Cap chute jam,A,dash
1003,LABELER_03,2026-11-03 14:00:00.000,2026-11-03 15:30:00.000,5400,W03,Label web break,B,dash
1004,CASEPACKER_04,2026-11-04 23:40:00.000,2026-11-05 00:25:00.000,2700,G08,Glue gun fault,C,dash
1005,FILLER_01,2026-11-05 07:15:00.000,NULL,NULL,E102,Bowl low level,A,dash
1006,CAPPER_02,2026-11-06 11:00:00.000,2026-11-06 11:20:00.000,1200,J17,Cap chute jam,B,dash
1002,CAPPER_02,2026-11-02 09:05:00.000,2026-11-02 10:35:00.000,5400,J17,Cap chute jam,A,dash
"""

# The same query pasted from SSMS "Results to text": fixed-width columns under a dashed line, a footer.
SQL_TEXT = """\
StopID      EquipmentName   StartTime                EndTime                  StopCode StopReason
----------- --------------- ------------------------ ------------------------ -------- ------------------
1001        FILLER_01       2026-11-02 06:10:00.000  2026-11-02 06:40:00.000  E102     Bowl low level
1002        CAPPER_02       2026-11-02 09:05:00.000  2026-11-02 10:35:00.000  J17      Cap chute jam
1003        LABELER_03      2026-11-03 14:00:00.000  2026-11-03 15:30:00.000  W03      Label web break
1005        FILLER_01       2026-11-05 07:15:00.000  NULL                     E102     Bowl low level

(4 rows affected)

Completion time: 2026-11-07T08:00:00.0000000+00:00
"""

# ---- 3. MES shift report with subtotal and total rows (production counts) ----------------------------
# Title lines above the header, a blank line between shifts, "Subtotal" rows per day and a "Total" row.
# Good / Reject per machine per shift. 6 data rows; 2 subtotals, 1 total, 1 blank, 1 "End of report".
MES_CSV = """\
MES Shift Production Report,,,,,,
Line: Line 3 (synthetic),,,,,,
Shift Date,Shift,Work Center,Shift Start,Shift End,Good Count,Reject Count
2026-11-02,A,Filler 1,2026-11-02 06:00,2026-11-02 14:00,41250,310
2026-11-02,A,Capper 2,2026-11-02 06:00,2026-11-02 14:00,41010,95
2026-11-02,B,Filler 1,2026-11-02 14:00,2026-11-02 22:00,39800,288
Subtotal 2026-11-02,,,,,122060,693
,,,,,,
2026-11-03,A,Filler 1,2026-11-03 06:00,2026-11-03 14:00,42100,250
2026-11-03,A,Capper 2,2026-11-03 06:00,2026-11-03 14:00,41900,120
2026-11-03,B,Labeler 3,2026-11-03 14:00,2026-11-03 22:00,40500,400
Subtotal 2026-11-03,,,,,124500,770
Total,,,,,246560,1463
End of report,,,,,,
"""

# ---- 4. Spanish stop log (semicolon CSV, Windows-1252, day-first dates, decimal commas) ----------------
# Plant locale es-MX. Row 4 has no end but a duration (end = start + duration); row 7 has neither (open).
# Row 6 "03/11/2026" would be March 11 month-first: the 13/11 in row 5 settles the column as day-first.
ES_CSV = """\
Fecha inicio;Fecha fin;Máquina;Código de falla;Motivo;Duración;Turno;Observaciones
02/11/2026 06:10;02/11/2026 06:40;Llenadora 1;E-102;Nivel bajo de tazón;30 min;A;Se rellenó el tazón
02/11/2026 09:05;;Taponadora 2;J-17;Atasco en canal de tapas;1,5 h;A;
13/11/2026 14:00;13/11/2026 15:30;Etiquetadora 3;W-03;Rotura de banda de etiquetas;1:30;B;Operador nuevo
03/11/2026 23:40;04/11/2026 00:25;Encajonadora 4;G-08;Falla de pistola de cola;45 minutos;C;
05/11/2026 07:15;;Llenadora 1;E-102;Nivel bajo de tazón;;A;Sigue abierta
"""


def main() -> None:
    _downtime_xlsx(HERE / "downtime_merged_headers.xlsx")
    (HERE / "sqlserver_stops.csv").write_text(SQL_CSV, encoding="utf-8", newline="\n")
    (HERE / "sqlserver_stops_results.txt").write_text(SQL_TEXT, encoding="utf-8", newline="\n")
    (HERE / "mes_shift_report_totals.csv").write_text(MES_CSV, encoding="utf-8", newline="\n")
    (HERE / "paradas_linea3_es.csv").write_bytes(ES_CSV.replace("\n", "\r\n").encode("cp1252"))


if __name__ == "__main__":
    main()
