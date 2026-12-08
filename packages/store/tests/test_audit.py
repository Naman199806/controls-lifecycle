"""store.audit pure helpers (brief 101): CSV export, clause map, LOTO input checks. No database."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone

import pytest

from store import audit
from store.errors import StoreInvalidInput

T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


def entry(**kw):
    base = dict(id=1, at=T0, user_id=uuid.UUID(int=1), action="problem_report.approved", source="db",
                line_id=None, machine_id=None, target_table="problem_report", target_id="r1", method=None,
                route=None, status_code=None, request_id=None, detail={"status": "approved"})
    base.update(kw)
    return audit.AuditEntry(**base)


def test_csv_has_header_and_one_row_per_entry():
    text = audit.to_csv([entry(), entry(id=2, action="api_key.created", detail={})])
    got = list(csv.reader(io.StringIO(text)))
    assert got[0] == list(audit.CSV_COLUMNS)
    assert [r[got[0].index("action")] for r in got[1:]] == ["problem_report.approved", "api_key.created"]
    assert got[1][got[0].index("at")] == "2026-12-08T06:00:00+00:00"


def test_csv_neutralises_spreadsheet_formulas():
    text = audit.to_csv([entry(route="=HYPERLINK(\"x\")", target_id="+1", request_id="@x", action="-a")])
    row = list(csv.reader(io.StringIO(text)))[1]
    cols = list(audit.CSV_COLUMNS)
    assert row[cols.index("route")].startswith("'=")
    assert row[cols.index("target_id")] == "'+1"
    assert row[cols.index("request_id")] == "'@x"
    assert row[cols.index("action")] == "'-a"


def test_clause_map_covers_each_evidence_kind_with_both_standards():
    for kind in ("problem_report", "sop", "pfmea", "training"):
        clauses = audit.EVIDENCE_CLAUSES[kind]
        standards = {c.standard for c in clauses}
        assert {"IATF 16949:2016", "ISO 9001:2015"} <= standards, kind
        assert all(c.clause and c.title for c in clauses)
    assert any(c.clause == "10.2.3" for c in audit.EVIDENCE_CLAUSES["problem_report"])
    assert any(c.clause == "7.2" for c in audit.EVIDENCE_CLAUSES["training"])


def test_energy_source_validation():
    ok = audit.EnergySourceIn(kind="electrical", label="Main disconnect", isolation_point="Q1 in panel +A1",
                              method="Lock off and try start")
    assert audit.check_energy_sources([ok]) == [ok]
    with pytest.raises(StoreInvalidInput):
        audit.check_energy_sources([])
    with pytest.raises(StoreInvalidInput):
        audit.check_energy_sources([audit.EnergySourceIn(kind="magic", label="x", isolation_point="y")])
    with pytest.raises(StoreInvalidInput):
        audit.check_energy_sources([audit.EnergySourceIn(kind="pneumatic", label="", isolation_point="V1")])
    with pytest.raises(StoreInvalidInput):
        audit.check_energy_sources([ok] * (audit.MAX_ENERGY_SOURCES + 1))


def test_audit_filter_rejects_bad_ranges():
    with pytest.raises(StoreInvalidInput):
        audit.AuditFilter(since=T0, until=datetime(2026, 1, 1, tzinfo=timezone.utc)).check()
    with pytest.raises(StoreInvalidInput):
        audit.AuditFilter(q="x" * 201).check()
    audit.AuditFilter(q="approved").check()


def test_secret_columns_are_never_exported():
    for col in ("hash", "token_hash", "secret_ref"):
        assert col in audit.EXPORT_DROP_COLUMNS
