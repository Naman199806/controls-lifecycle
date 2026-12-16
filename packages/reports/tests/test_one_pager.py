"""The one-pager PDF (brief 229): one page per person, footer on every page, order kept. Synthetic data."""
from __future__ import annotations

import io
import re
import zipfile

import reports
from rules import contribution as R


def record(name="Alex Gray", wins=1):
    return {
        "person": {"name": name, "title": "Technician", "department": "Maintenance", "manager": "Morgan Diaz"},
        "period": {"key": "2026-Q4", "label": "Q4 2026", "start": "2026-10-01", "end": "2026-12-31"},
        "metrics": [{"label": f"Number {i}", "display": str(i)} for i in range(40)],
        "top_wins": [{"title": "Capper jam fix", "role": "led", "on": "2026-11-02", "minutes_per_month": 120.0,
                      "savings_per_month": 300.0}] * wins,
        "open_goals": [{"title": "Cut MTTR", "due": "2026-12-31"}],
        "context": {"workload": {"sentence": "Open now: 2 tickets."}, "lines": [{"sentence": "Filler 1: context."}]},
        "charts": {"wins_over_time": [{"label": "Oct", "value": 1}], "goals_status": [{"label": "Open", "value": 1}],
                   "work_by_kind": [], "line_trend": [{"label": "Oct 1", "lines": 0.5, "plant": 0.6},
                                                      {"label": "Oct 8", "lines": None, "plant": 0.7}]},
        "notes": {"person": {"text": "<b>not markup</b> & fine"}},
        "footer": R.FOOTER,
    }


def pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", pdf))


def test_footer_is_the_rules_wording():
    assert reports.ONE_PAGER_FOOTER == R.FOOTER


def test_one_page_each_even_when_crowded_and_footer_on_every_page():
    pdf = reports.render_one_pagers_pdf([record(wins=5), record("Jamie Fox", wins=60)], compress=False)
    assert pdf.startswith(b"%PDF") and pages(pdf) == 2
    assert pdf.count(b"Facts from Racklore for discussion.") == 2


def test_zip_has_one_pdf_per_person_in_the_order_given():
    data = reports.render_one_pagers_zip([record("Zed"), record("Amy"), record("Amy")])
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert names == ["one-pager-Zed-2026-Q4.pdf", "one-pager-Amy-2026-Q4.pdf", "one-pager-Amy-2026-Q4-2.pdf"]
