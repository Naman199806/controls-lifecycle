"""Security regression: the only CSV export (web installed-base) neutralises formula cells."""
from pathlib import Path

CSV_TS = Path(__file__).resolve().parents[2] / "apps" / "web" / "lib" / "csv.ts"


def test_csv_export_prefixes_formula_cells():
    src = CSV_TS.read_text(encoding="utf-8")
    assert r"/^[=+\-@\t\r]/" in src, "formula-injection guard removed from devicesToCsv"
    assert "\"'\" + s" in src
