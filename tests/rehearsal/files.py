"""The files the plant hands over: an asset register, a storeroom list, last month's stop log with the names spelled
differently, and a manual that is only pictures. All invented sample data."""
from __future__ import annotations

import csv
import sys
from datetime import datetime, timedelta
from pathlib import Path

from plant import MACHINES

REPO = Path(__file__).resolve().parents[2]
LINE = "Sample Line 1"
PLANT = "Sample Bottling plant"


def _write(path: Path, rows: list[list]) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    return path


def make(out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    assets = [["ASSETNUM", "DESCRIPTION", "MANUFACTURER", "MODEL", "LOCATION", "PRIORITY"]]
    assets += [[f"SR-{m.key}", m.name, "Sample Machine Works", f"SMW-{100 + i}", LINE, "2"]
               for i, m in enumerate(MACHINES)]
    store = [["Part Number", "Description", "Mfr", "On Hand", "Bin", "Min", "Unit Cost"],
             ["1756-IB16/A", "16pt 24VDC input", "Allen-Bradley", "1", "C-02-01", "1", "412.00"],
             ["25B-D010N104", "PowerFlex 525 4kW", "Allen-Bradley", "1", "D-01-01", "1", "980.00"],
             ["6ES7 521-1BH10-0AA0", "DI 16x24VDC BA", "Siemens", "2", "C-03-01", "1", "185.00"]]
    day = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0) - timedelta(days=30)
    stops = [["Start", "End", "Machine", "Line", "Reason Code", "Reason", "Type"]]
    for i, m in enumerate((MACHINES[2], MACHINES[7], MACHINES[8], MACHINES[12])):
        a = day + timedelta(days=i * 3, hours=i)
        stops.append([a.strftime("%Y-%m-%d %H:%M"), (a + timedelta(minutes=12 + i)).strftime("%Y-%m-%d %H:%M"),
                      m.misspelt, LINE, "F12", "Jam at infeed", "Unplanned"])
    sys.path.insert(0, str(REPO / "packages" / "parser" / "tests" / "documents"))
    from scan_pdfs import scanned_manual

    manual = out / "SAMPLE_scanned_manual.pdf"
    manual.write_bytes(scanned_manual())
    return {"assets": _write(out / "asset_register_sample.csv", assets),
            "storeroom": _write(out / "storeroom_sample.csv", store),
            "stops": _write(out / "MES_downtime_sample.csv", stops), "manual": manual}
