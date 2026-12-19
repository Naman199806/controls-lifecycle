"""Pilot proof end to end (brief 278): scorecard rule -> sign-off -> case-study draft and LOI pack.

Crosses rules and reports with the same synthetic case the web mirror is pinned to. No database, no network.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone

from rules.pilot_scorecard import SignOff, approved_snapshots, compute_from_json, golden_vectors, record, verify_audit

from reports import render_case_study_docx, render_case_study_pdf, render_loi_pack_pdf

NOW = datetime(2027, 3, 15, 8, tzinfo=timezone.utc)


def test_only_approved_numbers_reach_the_case_study_and_the_trail_verifies():
    case = golden_vectors()[1]["inputs"]                         # a line with a volume flag and a shutdown week
    sc = compute_from_json(case)
    card = sc.lines[0]
    assert card.status == "ok" and card.flagged_weeks == 2 and card.recovered_minutes < card.recovered_minutes_all_weeks

    state = record(SignOff(), card, "approve", by="Jo Example", role="Plant manager", at=NOW, seen_digest=card.digest)
    assert verify_audit(state.audit)
    snaps = [s.model_dump(mode="json") for s in approved_snapshots(state)]
    assert snaps[0]["recovered_minutes"] == card.recovered_minutes        # the locked snapshot, not the all-weeks figure

    docx = zipfile.ZipFile(io.BytesIO(render_case_study_docx(snaps, plant_name="Sample Plant"))).read("word/document.xml").decode()
    assert "Sample Plant" not in docx and "A pilot plant" in docx          # anonymous by default
    assert f"{card.recovered_minutes:,.1f} minutes recovered" in docx
    assert render_case_study_pdf(snaps).startswith(b"%PDF")
    assert render_loi_pack_pdf(plant_name="Sample Plant", lines=[card.name]).startswith(b"%PDF")


def test_a_disputed_line_gives_the_case_study_nothing():
    card = compute_from_json(golden_vectors()[0]["inputs"]).lines[0]
    state = record(SignOff(), card, "dispute", by="Jo Example", role="Plant manager", at=NOW, comment="Week 3 had a rebuild")
    assert approved_snapshots(state) == []
