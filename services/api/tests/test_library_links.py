"""Machine knowledge links never point at pages that do not exist (bug audit, Dec 2026)."""
from api.routes.library import _cite_href


def test_incident_cite_opens_the_incident():
    assert _cite_href("incident", "abc") == "/incidents/abc"


def test_report_cite_opens_its_incident_report_or_nothing():
    assert _cite_href("report", "r1", "inc9") == "/incidents/inc9/report"
    assert _cite_href("report", "r1") is None  # never the old dead /problem-reports/{id}


def test_work_order_cite_has_no_link():
    assert _cite_href("work_order", "w1") is None
