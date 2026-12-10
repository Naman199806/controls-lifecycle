"""Bring any table (brief 145): the preview builder without a database, and the routes' refusals.
FakeLLM only; synthetic fixtures from tests/fixtures/tables."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from parser.tables import read_pasted, read_tables

from api.routes.table_import import build_preview

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "tests" / "fixtures" / "tables"
MACHINES = [("m1", "Filler 1"), ("m2", "Capper 2"), ("m3", "Labeler 3"), ("m4", "Case Packer 4")]
LINE = uuid.UUID("00000000-0000-0000-0000-0000000000c3")


def _preview(f, **kw):
    base = dict(sheet=None, line_id=LINE, line="Line 3", machines=MACHINES, aliases={}, source_name="stops",
                target=None, locale="en-US", saved=None, person=None, llm=None, use_ai=True,
                ideal_cycle_seconds=None, duration_units={})
    return build_preview(f=f, **{**base, **kw})


def _sql():
    return read_tables((FIX / "sqlserver_stops.csv").read_bytes(), "sqlserver_stops.csv")


def test_preview_rules_then_ai_for_what_is_left():
    llm = FakeLLM([LLMResponse(text=json.dumps({"columns": [
        {"header": "StopID", "field": "notes", "reason": "a row number from the database"},
        {"header": "EnteredBy", "field": "notes", "reason": "who typed the row"}]}), usage=Usage(50, 10), model="m")])
    out, usage = _preview(_sql(), llm=llm)
    cols = {c.header: (c.field, c.origin) for c in out.columns}
    assert cols["StartTime"] == ("start", "header") and cols["StopID"] == ("notes", "ai")
    assert next(c.reason for c in out.columns if c.header == "StopID") == "AI: a row number from the database"
    sent = llm.calls[0]["messages"][0].text
    assert "StopID" in sent and "StartTime" not in sent                 # only the unplaced columns go to the AI
    assert out.ai.status == "ok" and out.ai.label.startswith("AI proposal")
    assert usage[0] == "m"
    assert out.ready and not out.no_questions and out.missing == []
    assert out.target == "stops" and out.saved.status == "none"
    assert len(out.preview_rows) == 5 and out.preview_rows[0]["minutes"] == 30
    assert out.summary.imported == 5 and {r.code: r.rows for r in out.summary.reasons} == {"duplicate": [8], "no_end": [6]}
    assert [(m.raw, m.status) for m in out.machines][:1] == [("CASEPACKER_04", "review")]


def test_preview_without_ai_keeps_unplaced_as_notes():
    out, usage = _preview(_sql(), use_ai=False)
    assert usage is None and out.ai.status == "not_asked"
    assert {c.header: c.field for c in out.columns}["StopID"] is None
    assert out.summary.notes_columns == ["StopID", "EnteredBy"]          # kept, never dropped
    out2, _ = _preview(_sql(), llm=None)
    assert out2.ai.status == "not_configured"


def test_a_persons_choice_wins_and_missing_fields_are_listed():
    out, _ = _preview(_sql(), use_ai=False, person={"EndTime": "skip", "DurationSec": "skip"})
    assert {c.header: c.origin for c in out.columns}["EndTime"] == "person"
    assert out.missing == ["end or duration"] and not out.ready and out.preview_rows == []
    assert out.summary.reasons[0].code == "duplicate"                    # the file's own skips are still shown


def test_production_needs_the_ideal_cycle_time():
    f = read_tables((FIX / "mes_shift_report_totals.csv").read_bytes(), "mes.csv")
    out, _ = _preview(f, use_ai=False)
    assert out.target == "production" and out.needs == ["ideal_cycle_seconds"] and not out.ready
    ok, _ = _preview(f, use_ai=False, ideal_cycle_seconds=0.6)
    assert ok.ready and ok.preview_rows[0]["ideal_cycle_seconds"] == 0.6
    assert ok.summary.imported == 6 and ok.summary.skipped == 7


def test_saved_mapping_same_headers_no_questions_changed_headers_ask_again():
    from datetime import datetime, timezone

    class Saved:
        id = uuid.uuid4()
        source_name = "stops"
        target = "stops"
        options = {}
        confirmed_at = datetime(2026, 11, 7, tzinfo=timezone.utc)

    f = _sql()
    t = f.sheet(None)
    first, _ = _preview(f, use_ai=False)
    Saved.headers = t.headers
    Saved.mapping = {c.header: c.field or "notes" for c in first.columns}
    from rules.table_mapping import header_signature

    Saved.signature = header_signature(t.headers)
    llm = FakeLLM([])                                                    # never called
    again, usage = _preview(f, saved=Saved, llm=llm)
    assert again.saved.status == "reused" and again.no_questions and usage is None
    assert {c.origin for c in again.columns} == {"saved"}
    changed = read_pasted((FIX / "sqlserver_stops.csv").read_text().replace("EnteredBy", "Operator"))
    asked, _ = _preview(changed, saved=Saved, use_ai=False)
    assert asked.saved.status == "changed" and not asked.no_questions
    assert (asked.saved.added_headers, asked.saved.removed_headers) == (["Operator"], ["EnteredBy"])


def test_excel_sheet_choice():
    f = read_tables((FIX / "downtime_merged_headers.xlsx").read_bytes(), "downtime.xlsx")
    out, _ = _preview(f, use_ai=False)
    assert out.file.sheet == "Line 3 stops" and out.file.sheets[0].merged_header
    assert [s.name for s in out.file.unreadable_sheets] == ["Notes"]
    assert out.summary.imported == 5


# ---- routes: refusals that need no database -------------------------------------------------------------

@pytest.fixture
def client():
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from v3_harness import make_client, principal

    from api.routes import table_import

    c, who = make_client(table_import.router)
    c.app.dependency_overrides[table_import.get_table_mapping_llm] = lambda: None
    who.current = principal(scopes=frozenset({"ingest:write", "plant:read"}))
    return c


def test_nothing_uploaded_is_refused(client):
    r = client.post(f"/lines/{LINE}/table-import/preview", data={"source_name": "x"})
    assert r.status_code == 422


def test_unreadable_file_has_a_code(client):
    r = client.post(f"/lines/{LINE}/table-import/preview", files={"file": ("n.csv", b"1,2\n3,4\n", "text/csv")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_MES_INVALID"


def test_bad_mapping_json_is_refused(client):
    r = client.post(f"/lines/{LINE}/table-import/preview", data={"text": "Machine,Start\nA,2026-11-02 06:00\n",
                                                                 "mapping": "[1, 2]"})
    assert r.status_code == 422
