"""rules.org (brief 223): CSV validation and org health. Fixed rules, synthetic data."""
from __future__ import annotations

import pytest

from rules import org

DEPTS = [("production", "Production"), ("maintenance", "Maintenance and reliability"), ("quality", "Quality")]
CTX = org.ImportContext(departments=DEPTS, plants=["Akron", "Dayton"], lines={"Filler line 1": "Akron"},
                        projects=["Cap launch"], managers={})
HEAD = "email,title,department,plant,manager_email,dotted_line\n"


def preview(body: str, ctx: org.ImportContext = CTX) -> org.Preview:
    return org.validate_csv(HEAD + body, ctx)


def messages(p: org.Preview) -> str:
    return " | ".join(m for r in p.rows for m in r.errors)


def test_a_good_file_has_no_errors_and_resolves_names():
    p = preview("boss@x.example,Plant manager,production,Akron,,\n"
                "tech@x.example,Tech,Maintenance and reliability,akron,boss@x.example,line:Filler line 1;project:Cap launch\n")
    assert p.ok and p.error_count == 0
    tech = p.rows[1]
    assert tech.department == "maintenance" and tech.plant == "Akron" and tech.line == 3
    assert tech.dotted == [("line", "Filler line 1"), ("project", "Cap launch")]


def test_missing_columns_is_one_file_error():
    p = org.validate_csv("email,title\na@x.example,T\n", CTX)
    assert not p.ok and "department" in p.file_errors[0]


@pytest.mark.parametrize("row,needle", [
    ("not-an-email,T,production,Akron,,", "email"),
    ("a@x.example,,production,Akron,,", "title"),
    ("a@x.example,T,finance,Akron,,", "department"),
    ("a@x.example,T,production,Toledo,,", "plant"),
    ("a@x.example,T,production,Akron,ghost@x.example,", "manager"),
    ("a@x.example,T,production,Akron,a@x.example,", "themselves"),
    ("a@x.example,T,production,Akron,,line:Nope", "dotted"),
    ("a@x.example,T,production,Akron,,Filler", "dotted"),
])
def test_row_errors(row, needle):
    p = preview(row + "\n")
    assert not p.ok and needle in messages(p).lower()


def test_duplicate_email_and_cycle_in_the_file():
    p = preview("a@x.example,T,production,Akron,b@x.example,\n"
                "b@x.example,T,production,Akron,a@x.example,\n"
                "a@x.example,T,production,Akron,,\n")
    assert "twice" in messages(p) and "loop" in messages(p)


def test_cycle_with_the_existing_chart():
    ctx = org.ImportContext(departments=DEPTS, plants=["Akron"], managers={"boss@x.example": None,
                                                                          "mid@x.example": "boss@x.example"})
    p = preview("boss@x.example,T,production,Akron,mid@x.example,\n", ctx)
    assert not p.ok and "loop" in messages(p)


def test_a_manager_already_in_the_chart_is_fine_and_blank_department_only_warns():
    ctx = org.ImportContext(departments=DEPTS, plants=["Akron"], managers={"boss@x.example": None})
    p = preview("new@x.example,T,,Akron,boss@x.example,\n", ctx)
    assert p.ok and p.rows[0].action == "create" and p.rows[0].warnings
    assert preview("boss@x.example,T,quality,,,\n", ctx).rows[0].action == "update"


def test_too_many_rows():
    p = preview("".join(f"u{i}@x.example,T,production,Akron,,\n" for i in range(org.MAX_ROWS + 1)))
    assert not p.ok and p.file_errors


def test_health_lists_the_four_gaps():
    h = org.health(
        people_without_department=[{"user_id": "u1", "name": "A"}],
        lines=[("l1", "Filler"), ("l2", "Packer")], machines=[("m1", "Press", "l1"), ("m2", "Wrap", "l2")],
        owned=[("line", "l1")], direct_reports={"u2": 26, "u3": 25}, names={"u2": "Big", "u3": "Ok"},
        vacant=[{"position_id": "p9", "title": "QE"}])
    assert h["people_without_department"][0]["user_id"] == "u1"
    assert [x["id"] for x in h["lines_without_owner"]] == ["l2"]
    assert [x["id"] for x in h["machines_without_owner"]] == ["m2"]          # m1 is covered by its line's owner
    assert h["wide_spans"] == [{"user_id": "u2", "name": "Big", "direct_reports": 26}]
    assert h["vacant_positions"][0]["position_id"] == "p9"
