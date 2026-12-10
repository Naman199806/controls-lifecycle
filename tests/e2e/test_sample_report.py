"""E2E: scripts/sample_report.py turns the synthetic demo dataset into a sample PDF + Excel risk report.

The script uses the real parsers, the real storeroom matcher and the API's report code
(api.reports.build_report / render_pdf / render_xlsx). No database, no network, no LLM.
"""
from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("sample_report", ROOT / "scripts" / "sample_report.py")
sample_report = importlib.util.module_from_spec(_spec)
sys.modules["sample_report"] = sample_report
_spec.loader.exec_module(sample_report)


def test_default_output_is_docs_pilot_sample():
    assert sample_report.DEFAULT_OUT == ROOT / "docs" / "pilot" / "sample"


def test_build_sample_report_covers_every_demo_machine():
    report = sample_report.build_sample_report()
    assert report.summary.machines == 5          # brief 150: the demo story's Line 2 (Labeler, Palletizer have no PLC file)
    assert report.summary.devices == 13
    assert report.summary.spares_checked is True
    vendors = {d.vendor for d in report.devices}
    assert vendors == {"Rockwell Automation", "Siemens", "Mitsubishi Electric"}
    # Synthetic lifecycle facts are labelled as synthetic wherever they carry a source.
    for d in report.devices:
        if d.lifecycle.source_url is not None:
            assert "example.test" in d.lifecycle.source_url
    # The discontinued Ethernet module with no spare tops the list.
    assert report.devices[0].catalog_number.startswith("1756-")
    assert report.devices[0].lifecycle.status in {"discontinued", "end_of_life"}


def test_never_shows_uncited_compatible_verdict():
    report = sample_report.build_sample_report()
    for d in report.devices:
        for c in d.candidates:
            if c.verdict == "compatible":
                assert c.citations


def test_main_writes_pdf_and_xlsx(tmp_path):
    from openpyxl import load_workbook

    assert sample_report.main(["--out", str(tmp_path)]) == 0
    pdfs = sorted(tmp_path.glob("*.pdf"))
    xlsxs = sorted(tmp_path.glob("*.xlsx"))
    assert len(pdfs) == 1 and len(xlsxs) == 1
    assert pdfs[0].name.startswith("racklore-risk-") and pdfs[0].name.endswith(".pdf")
    assert pdfs[0].read_bytes()[:5] == b"%PDF-"
    wb = load_workbook(io.BytesIO(xlsxs[0].read_bytes()))
    assert "Devices" in wb.sheetnames
    ws = wb["Devices"]
    assert ws.max_row - 1 == 13
    assert (tmp_path / "README.md").exists()
    assert "synthetic" in (tmp_path / "README.md").read_text(encoding="utf-8").lower()


def test_output_is_byte_for_byte_reproducible(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    sample_report.main(["--out", str(a)])
    sample_report.main(["--out", str(b)])
    for f in a.iterdir():
        assert f.read_bytes() == (b / f.name).read_bytes(), f.name


def test_committed_sample_matches_the_script(tmp_path):
    """docs/pilot/sample/ is regenerated, not hand-edited: the committed files equal a fresh run."""
    committed = sample_report.DEFAULT_OUT
    if not committed.exists():
        pytest.skip("docs/pilot/sample not generated yet")
    sample_report.main(["--out", str(tmp_path)])
    fresh = {f.name for f in tmp_path.iterdir()}
    assert fresh <= {f.name for f in committed.iterdir()}
    for name in (n for n in fresh if n.endswith(".pdf")):  # README line endings vary by checkout
        assert (committed / name).read_bytes() == (tmp_path / name).read_bytes(), name
    # openpyxl's XML bytes depend on the Python version and on whether lxml is installed,
    # so the workbook is compared cell by cell instead.
    for name in (n for n in fresh if n.endswith(".xlsx")):
        assert _cells(committed / name) == _cells(tmp_path / name), name


def _cells(path):
    from openpyxl import load_workbook

    wb = load_workbook(path)
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in wb.worksheets}
