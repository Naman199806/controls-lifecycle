"""Write mes_downtime_sheet.xlsx (brief 243): the Excel shape of an MES downtime report. Synthetic.
Run: python tests/fixtures/pilot_ready/make_fixtures.py   (needs openpyxl). The CSV fixtures are plain text."""
from __future__ import annotations

from datetime import date, time
from pathlib import Path

from openpyxl import Workbook

ROWS = [
    (date(2026, 11, 2), time(6, 10), time(6, 40), "Filler 1", "E102 Bowl low level", "A"),
    (date(2026, 11, 2), time(9, 5), time(10, 35), "Capper 2", "J17 Cap chute jam", "A"),
    (date(2026, 11, 3), time(13, 0), time(13, 20), "Labeler 3", "Web break", "B"),
    (date(2026, 11, 4), time(15, 10), time(15, 55), "Case Packer 4", "G210 Glue pump", "B"),
]

if __name__ == "__main__":
    wb = Workbook()
    ws = wb.active
    ws.title = "Downtime Log"
    ws.append(["Date", "From", "To", "Machine", "Downtime Reason", "Shift"])
    for r in ROWS:
        ws.append(list(r))
    wb.save(Path(__file__).resolve().parent / "mes_downtime_sheet.xlsx")
