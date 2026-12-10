"""Founder pipeline rules (brief 142), no database: stage derivation, counts for the deck, due list, CSV."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
from uuid import UUID

import pytest

from store import pipeline as pl
from store.errors import StoreInvalidInput

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def prospect(n: int = 1, **kw) -> pl.Prospect:
    links = kw.pop("links", pl.LinkFacts())
    base = dict(id=UUID(int=n), organisation=f"Synthetic Plant {n}", kind="plant", person_name="Jordan Lee",
                person_role="Plant manager", city="Dayton", state="OH", source="MEP intro", notes=None,
                hand_stage="contacted", conversation_on=None, not_now_reason=None, not_now_on=None, next_action=None,
                next_action_on=None, links=links, created_by=None, created_at=NOW, updated_at=NOW)
    base.update(kw)
    return pl.Prospect(**base)


LOI_SENT = dict(loi_id=UUID(int=101), loi_status="sent", loi_sent_at=NOW)
LOI_SIGNED = dict(loi_id=UUID(int=101), loi_status="signed", loi_sent_at=NOW, loi_signed_on=TODAY)
PILOT = dict(plan_id=UUID(int=201), plan_kind="pilot", plan_status="active")
STUDY = dict(case_study_id=UUID(int=301), case_study_status="approved", case_study_approved_at=NOW)


# ---- stage rules ------------------------------------------------------------------------------------------------

def test_hand_stages_and_record_stages_in_order():
    assert pl.stage_of(prospect()) == "contacted"
    assert pl.stage_of(prospect(hand_stage="conversation_held", conversation_on=TODAY)) == "conversation_held"
    assert pl.stage_of(prospect(links=pl.LinkFacts(loi_id=UUID(int=9), loi_status="draft"))) == "contacted"
    assert pl.stage_of(prospect(links=pl.LinkFacts(**LOI_SENT))) == "loi_sent"
    assert pl.stage_of(prospect(links=pl.LinkFacts(**LOI_SIGNED))) == "loi_signed"
    assert pl.stage_of(prospect(links=pl.LinkFacts(**LOI_SIGNED, **PILOT))) == "pilot_live"
    assert pl.stage_of(prospect(links=pl.LinkFacts(**LOI_SIGNED, **PILOT, **STUDY))) == "case_study_approved"


def test_record_stage_wins_over_hand_stage_and_never_goes_back():
    p = prospect(hand_stage="conversation_held", conversation_on=TODAY, links=pl.LinkFacts(**LOI_SENT))
    assert pl.stage_of(p) == "loi_sent"
    # a sent letter that is later declined or expired still proves it was sent
    assert pl.stage_of(replace(p, links=pl.LinkFacts(**{**LOI_SENT, "loi_status": "declined"}))) == "loi_sent"
    # an ended pilot stays at pilot live (the clock started)
    assert pl.stage_of(prospect(links=pl.LinkFacts(**{**PILOT, "plan_status": "ended"}))) == "pilot_live"


def test_records_that_do_not_count():
    assert pl.record_stage(pl.LinkFacts(**{**PILOT, "plan_status": "proposed"})) is None     # clock not started
    assert pl.record_stage(pl.LinkFacts(**{**PILOT, "plan_status": "cancelled"})) is None
    assert pl.record_stage(pl.LinkFacts(**{**PILOT, "plan_kind": "line"})) is None
    assert pl.record_stage(pl.LinkFacts(**{**STUDY, "case_study_status": "sent_for_approval",
                                             "case_study_approved_at": None})) is None
    assert pl.record_stage(pl.LinkFacts(**{**STUDY, "case_study_status": "withdrawn"})) is None
    assert pl.record_stage(pl.LinkFacts(**{**STUDY, "case_study_status": "published"})) == "case_study_approved"


def test_not_now_holds_until_a_record_proves_the_prospect_moved_on():
    parked = prospect(not_now_reason="Budget frozen until Q3", not_now_on=TODAY)
    assert pl.stage_of(parked) == "not_now"
    assert pl.stage_of(replace(parked, links=pl.LinkFacts(**LOI_SENT))) == "not_now"
    assert pl.stage_of(replace(parked, links=pl.LinkFacts(**LOI_SIGNED))) == "loi_signed"
    assert pl.stage_of(replace(parked, links=pl.LinkFacts(**PILOT))) == "pilot_live"


# ---- counts for the deck ----------------------------------------------------------------------------------------

def test_counts_come_only_from_records():
    ps = [
        prospect(1),
        prospect(2, hand_stage="conversation_held", conversation_on=TODAY),
        prospect(3, hand_stage="conversation_held", conversation_on=TODAY, not_now_reason="No budget",
                 not_now_on=TODAY),                                  # parked after a real conversation: still counts
        prospect(4, links=pl.LinkFacts(**LOI_SENT)),                  # a sent letter proves a conversation
        prospect(5, links=pl.LinkFacts(**LOI_SIGNED, **PILOT)),
        prospect(6, links=pl.LinkFacts(**LOI_SIGNED, **{**PILOT, "plan_id": UUID(int=202), "plan_status": "ended"},
                                       **STUDY)),
    ]
    c = pl.counts(ps)
    assert (c.prospects, c.conversations_held, c.lois_sent, c.lois_signed) == (6, 5, 3, 2)
    assert (c.pilots_live, c.pilots_completed, c.case_studies_approved) == (1, 1, 1)
    assert c.by_stage["contacted"] == 1 and c.by_stage["not_now"] == 1 and c.by_stage["case_study_approved"] == 1
    assert sum(c.by_stage.values()) == 6


def test_deck_lines_one_plain_line_per_count():
    c = pl.PipelineCounts(prospects=9, conversations_held=7, lois_sent=3, lois_signed=1, pilots_live=0,
                          pilots_completed=0, case_studies_approved=0)
    assert pl.deck_lines(c) == [
        "7 conversations held with plants and manufacturing groups",
        "3 letters of intent sent",
        "1 letter of intent signed",
        "0 pilots live",
        "0 case studies approved in writing by the plants",
    ]
    assert "1 pilot completed" in pl.deck_lines(replace(c, pilots_completed=1))


# ---- due this week ----------------------------------------------------------------------------------------------

def test_due_this_week_includes_overdue_and_skips_parked():
    ps = [
        prospect(1, next_action="Call back", next_action_on=date(2026, 12, 15)),     # day 7: in
        prospect(2, next_action="Send deck", next_action_on=date(2026, 12, 16)),     # day 8: out
        prospect(3, next_action="Follow up", next_action_on=date(2026, 12, 1)),      # overdue: in, first
        prospect(4, next_action="Ping", next_action_on=TODAY, not_now_reason="Later", not_now_on=TODAY),
        prospect(5),
    ]
    assert [p.id.int for p in pl.due(ps, TODAY)] == [3, 1]


# ---- input checks -----------------------------------------------------------------------------------------------

def test_clean_checks_kind_and_lengths():
    ok = pl.clean(pl.ProspectIn(organisation="  Ohio MEP  ", kind="manufacturing_group", person_name=" ",
                                next_action="Intro call", next_action_on=TODAY))
    assert ok.organisation == "Ohio MEP" and ok.person_name is None
    with pytest.raises(StoreInvalidInput):
        pl.clean(pl.ProspectIn(organisation="X", kind="customer"))
    with pytest.raises(StoreInvalidInput):
        pl.clean(pl.ProspectIn(organisation=" ", kind="plant"))
    with pytest.raises(StoreInvalidInput):
        pl.clean(pl.ProspectIn(organisation="X", kind="plant", next_action_on=TODAY))      # a date needs an action
    with pytest.raises(StoreInvalidInput):
        pl.clean(pl.ProspectIn(organisation="X", kind="plant", notes="n" * 4001))


# ---- CSV --------------------------------------------------------------------------------------------------------

def test_csv_round_trip_keeps_every_field():
    ps = [
        prospect(1, notes='Said "call me in March", line 3', next_action="Call", next_action_on=date(2027, 3, 2)),
        prospect(2, kind="manufacturing_group", organisation="Synthetic MEP Centre", person_name=None,
                 hand_stage="conversation_held", conversation_on=date(2026, 12, 3)),
        prospect(3, kind="investor_intro", not_now_reason="Not raising yet", not_now_on=TODAY),
    ]
    text = pl.to_csv(ps)
    assert text.splitlines()[0] == ",".join(pl.CSV_COLUMNS)
    got, bad = pl.parse_csv(text, today=TODAY)
    assert bad == []
    assert [g.prospect.organisation for g in got] == [p.organisation for p in ps]
    assert [g.prospect.kind for g in got] == ["plant", "manufacturing_group", "investor_intro"]
    assert got[0].prospect.notes == 'Said "call me in March", line 3'
    assert got[0].prospect.next_action_on == date(2027, 3, 2) and got[0].stage == "contacted"
    assert got[1].stage == "conversation_held" and got[1].conversation_on == date(2026, 12, 3)
    assert got[2].not_now_reason == "Not raising yet"


def test_csv_export_defuses_formulas_and_import_undoes_it():
    text = pl.to_csv([prospect(1, organisation="=HYPERLINK(\"x\")", notes="+1 555")])
    assert "'=HYPERLINK" in text and "'+1 555" in text
    got, _ = pl.parse_csv(text, today=TODAY)
    assert got[0].prospect.organisation == '=HYPERLINK("x")' and got[0].prospect.notes == "+1 555"


def test_csv_import_from_a_spreadsheet_with_labels_and_errors():
    text = ("Organization,Type,Person,Role,City,State,Source,Stage,Next action,Next_action_on\n"
            "Synthetic Bottling,Plant,Sam Ortiz,Maintenance lead,Akron,OH,Trade show,,Call,2026-12-12\n"
            "Synthetic SME chapter,MEP centre,,,,,,Conversation held,,\n"
            "Synthetic Foods,Plant,,,,,,LOI signed,,\n"
            ",Plant,,,,,,,,\n"
            "Synthetic Co,Customer,,,,,,,,\n"
            "Synthetic Dairy,plant,,,,,,,,next tuesday\n"
            ",,,,,,,,,\n")
    got, bad = pl.parse_csv(text, today=TODAY)
    assert [g.prospect.organisation for g in got] == ["Synthetic Bottling", "Synthetic SME chapter", "Synthetic Foods"]
    assert got[0].prospect.person_role == "Maintenance lead" and got[0].prospect.next_action_on == date(2026, 12, 12)
    assert got[1].prospect.kind == "manufacturing_group" and got[1].conversation_on == TODAY
    # a later stage is never typed in: it comes from the linked record
    assert got[2].stage == "conversation_held" and "linked" in (got[2].note or "")
    assert [line for line, _ in bad] == [5, 6, 7]


def test_csv_needs_the_two_required_columns():
    with pytest.raises(StoreInvalidInput):
        pl.parse_csv("person,role\nA,B\n", today=TODAY)
    with pytest.raises(StoreInvalidInput):
        pl.parse_csv("", today=TODAY)
