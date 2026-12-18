"""Report packs (brief 244): numbers, scope proof, the four packs, text and PDF. Synthetic data (the sample company)."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from reports import packs as P
from store.org_fake import FakeOrg

NOW = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "metric_format.json").read_text())
ORG = FakeOrg()
LINES = [("line-a1", ["u-sup.filler"]), ("line-a2", ["u-sup.pack"]), ("line-d1", ["u-sup.extr"]), ("line-none", [])]
PEOPLE = [f"u-{s}" for s in ("sup.filler", "sup.pack", "sup.extr", "op.one", "op.two", "op.three", "op.four", "dana.ortiz",
                              "prod.akron", "tech.one")]


def card(line_id: str, name: str, owner: str, *, oee=71.2, goal=85.0, week=412.4, normal=300.0, waiting=3, risky=1):
    return {
        "line_id": line_id, "name": name, "plant_id": "plant-akron", "plant_name": "Akron", "has_data": True, "connect": None,
        "owner": {"user_id": owner, "name": f"Name of {owner}", "department": "Production"},
        "oee": {"value": oee, "goal": goal, "below": oee < goal},
        "downtime": {"today": 10.0, "week": week, "normal_day": 50.0, "week_normal": normal, "today_over": False, "week_over": True},
        "biggest_loss": {"label": "Capper jam", "machine_id": "m1", "machine_name": "Capper", "minutes": 88.0},
        "stops_waiting": waiting,
        "overdue_tickets": {"count": 2, "items": []},
        "projects_at_risk": {"count": risky, "items": [{"id": f"p-{line_id}", "title": f"Fix {name}", "detail": "Past its date",
                                                        "href": f"/projects/p-{line_id}"}] * risky},
        "changes_waiting": {"count": 0, "items": []}, "trust": {"status": "trusted", "label": "ok", "reasons": [], "gaps": [],
                                                                  "minutes_affected": 0},
        "score": 5, "why": [],
    }


CARDS = [card("line-a1", "Filler 1", "u-sup.filler"), card("line-a2", "Packaging 2", "u-sup.pack"),
         card("line-d1", "Extruder 1", "u-sup.extr", oee=60.0, week=900)]


def scope(user: str) -> P.Scope:
    return P.scope_for(ORG, user, lines=LINES, people=PEOPLE)


def build(key, data, user="u-sup.filler"):
    return P.build_pack(key, data, scope=scope(user), recipient={"user_id": user, "name": "Recipient"},
                        period=P.period_for(key, date(2026, 12, 21)), now=NOW)


# ---- numbers ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value,unit,expected", GOLDEN["cases"])
def test_numbers_are_written_like_the_web_writes_them(value, unit, expected):
    assert P.format_metric(value, unit) == expected


def test_a_change_gets_a_real_minus_sign():
    assert P.signed(-5, "min") == "−5 min" and P.signed(12, "min") == "+12 min" and P.signed(0, "min") == "0 min"


def test_a_missing_value_is_no_data_never_zero():
    c = P.cell("OEE", None, "%")
    assert c["status"] == "no_data" and c["display"] == "No data yet" and c["value"] is None


# ---- periods and the catalogue -------------------------------------------------------------------------------------------

def test_weekly_period_is_the_seven_days_before_the_send_day():
    p = P.period_for("line_owner_weekly", date(2026, 12, 21))        # a Monday
    assert (p["start"], p["end"], p["key"]) == ("2026-12-14", "2026-12-20", "2026-W51")


def test_monthly_period_is_the_month_before_even_across_a_year_end():
    assert P.period_for("plant_monthly", date(2027, 1, 1)) == {"key": "2026-12", "label": "December 2026",
                                                              "start": "2026-12-01", "end": "2026-12-31"}


def test_four_packs_each_tied_to_an_access_row():
    assert set(P.PACKS) == {"line_owner_weekly", "department_weekly", "plant_monthly", "pilot_weekly"}
    assert {d.page_key for d in P.PACKS.values()} == {"my-lines", "department-queue", "plant", "go-live"}
    assert P.PACKS["plant_monthly"].cadence == "monthly"


# ---- the scope proof (brief 244 item 3) ----------------------------------------------------------------------------------------

def test_a_line_lead_opens_only_the_line_they_own_and_the_people_under_them():
    s = scope("u-sup.filler")
    assert s.line_ok("line-a1") and not s.line_ok("line-a2") and not s.line_ok("line-d1") and not s.line_ok("line-none")
    assert s.person_ok("u-op.one") and not s.person_ok("u-op.three") and not s.person_ok("u-dana.ortiz")


def test_a_manager_opens_the_lines_their_people_own():
    s = scope("u-prod.akron")
    assert s.line_ok("line-a1") and s.line_ok("line-a2") and not s.line_ok("line-d1")


def test_plant_leadership_and_admins_open_every_line():
    assert scope("u-dana.ortiz").line_ok("line-d1") and scope("u-sam.reyes").line_ok("line-d1")


@pytest.mark.parametrize("user", ["u-sup.filler", "u-sup.pack", "u-prod.akron", "u-op.one", "u-tech.one", "u-dana.ortiz"])
def test_line_owner_pack_never_names_a_line_or_person_the_recipient_cannot_open(user):
    pack = build("line_owner_weekly", CARDS, user)
    lines, people = P.pack_ids(pack)
    s = scope(user)
    assert all(s.line_ok(x) for x in lines) and all(s.person_ok(x) for x in people)
    if user == "u-sup.filler":
        assert lines == {"line-a1"} and people == {"u-sup.filler"}
        assert "Extruder" not in P.render_text(pack) and "Name of u-sup.pack" not in P.render_text(pack)


def test_an_owner_name_is_left_out_when_the_recipient_cannot_open_that_person():
    pack = build("line_owner_weekly", CARDS, "u-prod.akron")       # sees both leads, not the Dayton one
    text = P.render_text(pack)
    assert "Owner: Name of u-sup.filler" in text and "Name of u-sup.extr" not in text


def test_department_pack_drops_someone_elses_personal_goal():
    data = {"department": {"key": "production", "name": "Production"},
            "goals": [{"title": "Cut downtime", "kpi": "downtime_minutes", "unit": "min", "value": 300, "target": 250, "status": "at_risk"},
                      {"title": "Alex's goal", "unit": "", "value": 1, "target": 2, "person_id": "u-op.one"},
                      {"title": "Marlow's goal", "unit": "", "value": 1, "target": 2, "person_id": "u-sup.extr"}],
            "queue": {"opened": 5, "closed": 3, "open": 4, "breached": 1}, "projects_at_risk": [
                {"title": "In scope", "line_id": "line-a1"}, {"title": "Out of scope", "line_id": "line-d1"}]}
    pack = build("department_weekly", data, "u-sup.filler")
    text = P.render_text(pack)
    assert "Cut downtime" in text and "Alex's goal" in text and "Marlow's goal" not in text
    assert "In scope" in text and "Out of scope" not in text


def test_a_pack_that_leaks_is_refused_not_sent():
    leaky = {"key": "x", "sections": [{"cells": [], "rows": [{"label": "Dayton", "line_id": "line-d1", "cells": []}]}]}
    with pytest.raises(P.ScopeLeak):
        P.assert_in_scope(leaky, scope("u-sup.filler"))
    leaky["sections"][0]["rows"][0] = {"label": "Marlow", "person_id": "u-sup.extr", "cells": []}
    with pytest.raises(P.ScopeLeak):
        P.assert_in_scope(leaky, scope("u-sup.filler"))


def test_department_pack_needs_a_department():
    nobody = P.Scope(viewer_id="u-new")
    with pytest.raises(P.PackNotAllowed):
        P.build_pack("department_weekly", {}, scope=nobody, recipient={}, period=P.period_for("department_weekly", date(2026, 12, 21)),
                     now=NOW)


# ---- the packs ------------------------------------------------------------------------------------------------------------

def test_line_owner_pack_carries_the_cards_numbers_unchanged():
    pack = build("line_owner_weekly", CARDS)
    kpis = pack["sections"][0]["rows"][0]
    oee, down = kpis["cells"]
    assert (oee["value"], oee["goal"], oee["display"], oee["goal_display"]) == (71.2, 85.0, "71%", "85%")
    assert (down["value"], down["normal"], down["display"]) == (412.4, 300.0, "412 min")
    assert pack["sections"][1]["rows"][0]["cells"][0]["display"] == "88 min"
    assert pack["sections"][2]["rows"][0]["cells"][0]["display"] == "3 stops"
    assert [x["key"] for x in pack["sections"]] == ["kpis", "losses", "untagged", "projects"]


def test_a_line_without_data_says_how_to_connect_it_and_a_clean_line_is_not_listed_as_untagged():
    c = card("line-a1", "Filler 1", "u-sup.filler", waiting=0)
    quiet = dict(card("line-a1", "Filler 1", "u-sup.filler"), has_data=False, oee=None, downtime=None, biggest_loss=None,
                 connect={"message": "Connect this line's data", "href": "/lines/line-a1/data"})
    pack = build("line_owner_weekly", [c])
    assert pack["sections"][2]["rows"] == []
    assert "Every stop has a reason." in P.render_text(pack)
    text = P.render_text(build("line_owner_weekly", [quiet]))
    assert "Connect this line's data" in text


def test_untagged_stops_are_listed_biggest_first():
    a, b = card("line-a1", "Filler 1", "u-sup.filler", waiting=2), card("line-a2", "Packaging 2", "u-sup.pack", waiting=9)
    rows = build("line_owner_weekly", [a, b], "u-prod.akron")["sections"][2]["rows"]
    assert [r["label"] for r in rows] == ["Packaging 2", "Filler 1"]


def test_plant_monthly_shows_departments_side_by_side_and_says_when_cost_is_unknown():
    data = {"plant": {"id": "plant-akron", "name": "Akron"},
            "plant_kpis": [{"kpi": "oee", "label": "OEE", "value": 70.6, "unit": "%", "status": "live"}],
            "departments": [{"name": "Production", "kpis": [{"kpi": "oee", "label": "OEE", "value": 70.6, "unit": "%"}],
                             "queue": {"opened": 9, "closed": 7, "open": 5, "breached": 1}},
                            {"name": "Maintenance", "kpis": [], "queue": {"opened": 4, "closed": 4, "open": 0, "breached": 0}}],
            "cost_of_downtime": {"value": None, "status": "no_data", "note": "Set the plant's cost per hour."},
            "wins": [{"title": "Capper fix", "line_id": "line-a1", "minutes_per_day": 42.0}, {"title": "Hidden", "line_id": "line-d1"}]}
    pack = build("plant_monthly", data, "u-prod.akron")
    assert [s["key"] for s in pack["sections"]] == ["plant", "departments", "cost", "wins"]
    assert [r["label"] for r in pack["sections"][1]["rows"]] == ["Production", "Maintenance"]
    assert pack["sections"][2]["cells"][0]["display"] == "No data yet"
    text = P.render_text(pack)
    assert "Capper fix" in text and "Hidden" not in text and "70.6" not in text and "71%" in text


def test_pilot_pack_lists_failed_checks_with_the_fix_and_first_wins():
    data = {"lines": [{"line_id": "line-a1", "name": "Filler 1", "passed": 4, "total": 6, "status": "in_progress",
                       "days_since_first_data": 9, "first_win": "Capper jam fixed", "first_win_at": "2026-12-18",
                       "items": [{"title": "At least 14 days of stops", "passed": False, "number": "9 days of stops",
                                  "fix": "Import 5 more days of stops."}, {"title": "The line has an owner", "passed": True,
                                                                          "number": "Taylor Moss"}]},
                      {"line_id": "line-d1", "name": "Extruder 1", "passed": 6, "total": 6, "status": "ready", "items": []}]}
    pack = build("pilot_weekly", data)
    text = P.render_text(pack)
    assert "Filler 1" in text and "Import 5 more days of stops." in text and "Capper jam fixed" in text
    assert "Extruder" not in text


# ---- rendering ---------------------------------------------------------------------------------------------------------------

def test_text_and_pdf_carry_the_same_figures_and_the_footer():
    pack = build("line_owner_weekly", CARDS)
    text = P.render_text(pack, "https://app.example")
    assert text.startswith("Line owner weekly · Dec 14 to Dec 20") and P.PACK_FOOTER in text
    assert "OEE: 71% (goal 85%)" in text and "Downtime this week: 412 min (normal 300 min)" in text
    assert text.endswith("https://app.example/reports/schedules")
    pdf = P.render_pdf(pack, compress=False)
    assert pdf.startswith(b"%PDF") and b"Line owner weekly" in pdf and b"Built for you from what you can open" in pdf
    assert len(re.findall(rb"/Type /Page\b", pdf)) >= 1


def test_a_crowded_pack_is_cut_with_a_count_not_spilled():
    many = [card(f"line-{i}", f"Line {i}", "u-dana.ortiz") for i in range(150)]
    s = P.Scope(viewer_id="u-dana.ortiz", all_lines=True, all_people=True)
    pack = P.build_pack("line_owner_weekly", many, scope=s, recipient={}, period=P.period_for("line_owner_weekly", date(2026, 12, 21)),
                        now=NOW)
    sec = pack["sections"][0]
    assert len(sec["rows"]) == P.MAX_ROWS and sec["more"] == 90
    assert "and 90 more on the page" in P.render_text(pack)
