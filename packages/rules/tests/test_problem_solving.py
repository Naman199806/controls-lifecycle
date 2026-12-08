"""rules.problem_solving (brief 89): report shape, completeness per discipline, 5-Why and fishbone
structure, recurrence. Deterministic: no LLM, no I/O. Synthetic data only."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from rules import problem_solving as ps

T0 = datetime(2026, 11, 20, 6, 40, tzinfo=timezone.utc)
EV = ps.Evidence(kind="event", ref="ev-1", label="Checked: vacuum at gripper 0.2 bar")


def act(**kw):
    d = dict(id="a1", title="Swap the vacuum cup set", kind="corrective", term="long", owner="M. Diaz",
             due_on=date(2026, 12, 15), status="open")
    d.update(kw)
    return ps.ReportAction(**d)


def rca_ok(**kw):
    d = dict(root_causes=[ps.RootCause(statement="Vacuum cup worn past its 6-month life", category="material",
                                       kind="occurrence", evidence=[EV])])
    d.update(kw)
    return ps.Rca(**d)


def good_3d(**kw):
    d = dict(kind="3d", disciplines={
        "D1": ps.Discipline(text={"what": "Gripper drops cartons", "where": "Palletizer cell 3",
                                  "when": "Night shift 2026-11-20", "how_much": "40 min down, 12 cartons"}),
        "D2": ps.Discipline(text={"containment": "Spare cup set fitted, 100% check of pallets"},
                            actions=[act(id="c1", kind="containment", term="short", title="Fit the spare cup set",
                                         due_on=None, owner=None, status="done")]),
        "D3": ps.Discipline(text={"root_cause": "Worn vacuum cups", "corrective_action": "Replace on a 4-month PM",
                                  "verification": "No drop in 2 weeks of production"},
                            actions=[act()]),
    }, rca=rca_ok())
    d.update(kw)
    return ps.Report(**d)


def good_8d():
    r = {
        "D0": {"text": {"emergency_response": "Line stopped, cell locked out"}},
        "D1": {"team": [{"name": "M. Diaz", "role": "leader"}, {"name": "K. Obi", "role": "controls"}]},
        "D2": {"text": {"what": "Gripper drops cartons", "where": "Cell 3", "when": "Nights", "how_much": "3 stops"}},
        "D3": {"text": {"containment": "Spare cups fitted"}},
        "D4": {"text": {"occurrence_root_cause": "Cups worn", "escape_root_cause": "Vacuum not monitored"}},
        "D5": {"text": {"chosen_actions": "Vacuum switch alarm and cup PM"},
               "actions": [act().model_dump()]},
        "D6": {"text": {"implementation": "Switch fitted 2026-12-01", "validation": "Zero drops over 3 weeks"}},
        "D7": {"text": {"pm_change": "Cup swap every 4 months", "lessons_learned": "Monitor consumables"}},
        "D8": {"text": {"closure": "Closed by the maintenance manager"}},
    }
    return ps.Report(kind="8d", disciplines=r, rca=rca_ok())


def codes(result):
    return sorted({i.code for i in result.issues if i.blocking})


# ---- layout ------------------------------------------------------------------------------

def test_layouts_list_the_standard_disciplines():
    assert [d.key for d in ps.layout("3d")] == ["D1", "D2", "D3"]
    assert [d.key for d in ps.layout("8d")] == ["D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"]
    d4 = next(d for d in ps.layout("8d") if d.key == "D4")
    assert {f.key for f in d4.fields} == {"occurrence_root_cause", "escape_root_cause"}
    with pytest.raises(ps.ProblemSolvingInputError):
        ps.layout("5d")


def test_empty_report_has_every_discipline_blank():
    r = ps.empty_report("8d")
    assert sorted(r.disciplines) == [f"D{i}" for i in range(9)]
    assert r.rca.fishbone.effect == "" and r.rca.root_causes == []


def test_model_rejects_unknown_shapes():
    with pytest.raises(ValidationError):
        ps.ReportAction(id="x", title="t", kind="containment", term="medium")
    with pytest.raises(ValidationError):
        ps.Cause(id="c", category="money", text="Budget")
    with pytest.raises(ValidationError):
        ps.Report(kind="3d", disciplines={"D9": {}})


# ---- completeness ------------------------------------------------------------------------

def test_complete_3d_and_8d_pass():
    for r in (good_3d(), good_8d()):
        res = ps.check_report(r)
        assert res.ready, [i.message for i in res.issues]
        assert res.policy_version == ps.POLICY_VERSION and ps.SOURCE in res.source


def test_missing_required_field_blocks_review():
    r = good_3d()
    r.disciplines["D1"].text["how_much"] = "  "
    res = ps.check_report(r)
    assert not res.ready and codes(res) == ["missing_field"]
    issue = next(i for i in res.issues if i.blocking)
    assert (issue.discipline, issue.field) == ("D1", "how_much")


def test_root_cause_without_evidence_blocks():
    r = good_3d(rca=ps.Rca(root_causes=[ps.RootCause(statement="Worn cups", category="material")]))
    assert "root_cause_without_evidence" in codes(ps.check_report(r))
    r = good_3d(rca=ps.Rca())
    assert "no_root_cause" in codes(ps.check_report(r))


def test_root_cause_resting_on_a_hypothesis_is_not_evidence():
    r = good_3d(rca=ps.Rca(root_causes=[ps.RootCause(statement="Worn cups", category="material",
                                                       evidence=[ps.Evidence(kind="hypothesis", ref="", label="guess")])]))
    assert "root_cause_without_evidence" in codes(ps.check_report(r))


def test_permanent_action_needs_owner_and_due_date():
    r = good_3d()
    r.disciplines["D3"].actions = [act(owner=None, due_on=None)]
    assert codes(ps.check_report(r)) == ["permanent_action_missing_due", "permanent_action_missing_owner"]
    # a short-term action without owner is fine; a cancelled long-term one is ignored
    r.disciplines["D3"].actions = [act(term="short", owner=None, due_on=None), act(id="a2", status="cancelled",
                                                                                  owner=None, due_on=None)]
    assert "permanent_action_missing_owner" not in codes(ps.check_report(r))


def test_containment_must_be_short_term():
    with pytest.raises(ValidationError):
        act(kind="containment", term="long")


def test_no_verification_blocks():
    r = good_3d()
    r.disciplines["D3"].text["verification"] = ""
    assert codes(ps.check_report(r)) == ["missing_field", "no_verification"]
    r8 = good_8d()
    r8.disciplines["D6"].text["validation"] = ""
    assert "no_verification" in codes(ps.check_report(r8))


def test_8d_needs_team_a_permanent_action_and_recurrence_prevention():
    r = good_8d()
    r.disciplines["D1"].team = []
    r.disciplines["D5"].actions = []
    r.disciplines["D7"].text = {"lessons_learned": "Monitor consumables"}
    got = codes(ps.check_report(r))
    assert "missing_team" in got and "no_permanent_action" in got and "no_recurrence_prevention" in got


def test_containment_text_or_action_satisfies_3d_d2():
    r = good_3d()
    r.disciplines["D2"].text = {}
    assert ps.check_report(r).ready           # the containment action is enough
    r.disciplines["D2"].actions = []
    assert "missing_field" in codes(ps.check_report(r))


def test_pending_ai_suggestion_is_a_warning_not_a_block():
    fb = ps.Fishbone(effect="Drops", causes=[ps.Cause(id="s1", category="machine", text="Valve sticks",
                                                      origin="ai", status="suggested")])
    r = good_3d(rca=rca_ok(fishbone=fb))
    res = ps.check_report(r)
    assert res.ready
    assert [i.code for i in res.issues] == ["pending_suggestion"]


# ---- 5-Why -------------------------------------------------------------------------------

def test_five_why_each_why_needs_evidence_or_hypothesis():
    fw = ps.FiveWhy(problem="Cartons drop", whys=[
        ps.Why(text="Vacuum lost", evidence=[EV]),
        ps.Why(text="Cup torn"),                                  # neither evidence nor hypothesis
        ps.Why(text="Past its life", hypothesis=True),
    ])
    issues = ps.validate_five_why(fw)
    assert [(i.code, i.field) for i in issues if i.blocking] == [
        ("why_without_evidence", "whys[1]"), ("root_cause_on_hypothesis", "whys[2]")]


def test_five_why_with_evidence_all_the_way_is_clean():
    fw = ps.FiveWhy(problem="Cartons drop", whys=[ps.Why(text="Vacuum lost", evidence=[EV]),
                                                  ps.Why(text="Cup worn", evidence=[EV])])
    assert ps.validate_five_why(fw) == []


def test_five_why_bounds():
    assert [i.code for i in ps.validate_five_why(ps.FiveWhy(problem="x", whys=[]))] == ["empty_five_why"]
    with pytest.raises(ValidationError):
        ps.FiveWhy(problem="x", whys=[ps.Why(text=f"w{i}", evidence=[EV]) for i in range(ps.MAX_WHYS + 1)])
    issues = ps.validate_five_why(ps.FiveWhy(problem="", whys=[ps.Why(text=" ", evidence=[EV])]))
    assert {i.code for i in issues} == {"missing_field"}


def test_five_why_problems_block_review():
    fw = ps.FiveWhy(problem="Drops", whys=[ps.Why(text="Cup torn")])
    assert "why_without_evidence" in codes(ps.check_report(good_3d(rca=rca_ok(five_why=fw))))


# ---- fishbone ----------------------------------------------------------------------------

def test_fishbone_six_m_and_accepted_causes_need_evidence():
    assert ps.SIX_M == ("man", "machine", "method", "material", "measurement", "environment")
    fb = ps.Fishbone(effect="Drops", causes=[
        ps.Cause(id="c1", category="machine", text="Vacuum switch missing", status="accepted", evidence=[EV]),
        ps.Cause(id="c2", category="method", text="No cup PM", status="accepted"),
        ps.Cause(id="c3", category="environment", text="Dusty cartons", status="rejected"),
        ps.Cause(id="c1", category="man", text="Duplicate id", status="suggested"),
    ])
    got = [(i.code, i.field) for i in ps.validate_fishbone(fb)]
    assert ("accepted_cause_without_evidence", "causes[c2]") in got
    assert ("duplicate_cause_id", "causes[c1]") in got
    by_cat = ps.fishbone_by_category(fb)
    assert list(by_cat) == list(ps.SIX_M) and [c.id for c in by_cat["machine"]] == ["c1"]


def test_fishbone_needs_an_effect_when_it_has_causes():
    fb = ps.Fishbone(effect="", causes=[ps.Cause(id="c1", category="machine", text="x", evidence=[EV],
                                                 status="accepted")])
    assert [i.code for i in ps.validate_fishbone(fb)] == ["missing_field"]


def test_is_is_not_rows_need_both_sides():
    iin = [ps.IsIsNot(dimension="where", is_="Cell 3", is_not="Cells 1, 2"),
           ps.IsIsNot(dimension="when", is_="Nights", is_not="")]
    assert [(i.code, i.field) for i in ps.validate_is_is_not(iin)] == [("missing_field", "is_is_not[when]")]


# ---- short / long term --------------------------------------------------------------------

def test_open_long_term_actions_listed_with_links():
    r = good_3d()
    r.disciplines["D3"].actions = [act(proposal_id="11111111-1111-1111-1111-111111111111", part_ids=["p-1"]),
                                   act(id="a2", status="done"), act(id="a3", term="short")]
    got = ps.open_long_term_actions(r)
    assert [a.id for a in got] == ["a1"] and got[0].proposal_id and got[0].part_ids == ["p-1"]


# ---- recurrence --------------------------------------------------------------------------

def occ(i, days_ago, machine="m1", code="E-101", cat=None):
    return ps.Occurrence(id=f"i{i}", machine_id=machine, fault_code=code, root_cause_category=cat,
                         started_at=T0 - timedelta(days=days_ago))


def test_recurrence_same_machine_and_fault_code_inside_window_suggests_8d():
    cur = occ(0, 0)
    hist = [occ(1, 10), occ(2, 200), occ(3, 5, machine="m2"), occ(4, 3, code="E-999"), occ(0, 0)]
    r = ps.check_recurrence(cur, hist, kind="3d", window_days=90)
    assert r.recurring and r.suggest_kind == "8d"
    assert [m.id for m in r.matches] == ["i1"] and r.matches[0].reason == "same machine and fault code"
    assert r.window_days == 90 and "8D" in r.message


def test_recurrence_fault_codes_compare_normalised():
    r = ps.check_recurrence(occ(0, 0, code=" e-101 "), [occ(1, 1, code="E-101")], kind="3d")
    assert r.recurring


def test_recurrence_by_root_cause_category():
    cur = occ(0, 0, code=None, cat="material")
    r = ps.check_recurrence(cur, [occ(1, 30, code="X", cat="material")], kind="8d")
    assert r.recurring and r.suggest_kind is None          # already an 8D
    assert r.matches[0].reason == "same machine and root cause category"


def test_no_recurrence_outside_window_or_without_machine():
    assert not ps.check_recurrence(occ(0, 0), [occ(1, 91)], kind="3d", window_days=90).recurring
    nomachine = ps.Occurrence(id="x", machine_id=None, fault_code="E-101", started_at=T0)
    assert not ps.check_recurrence(nomachine, [occ(1, 1)], kind="3d").recurring
    with pytest.raises(ps.ProblemSolvingInputError):
        ps.check_recurrence(occ(0, 0), [], kind="3d", window_days=0)


def test_future_occurrences_do_not_count():
    assert not ps.check_recurrence(occ(0, 10), [occ(1, 0)], kind="3d").recurring


# ---- confirmed knowledge -------------------------------------------------------------------

def test_confirmed_knowledge_from_an_approved_report():
    r = good_3d()
    k = ps.confirmed_knowledge(r)
    assert k.root_causes[0].statement.startswith("Vacuum cup")
    assert k.root_cause_category == "material"
    assert k.permanent_fixes == ["Swap the vacuum cup set"]


def test_no_confirmed_knowledge_from_unevidenced_causes():
    r = good_3d(rca=ps.Rca(root_causes=[ps.RootCause(statement="Guess", category="man")]))
    k = ps.confirmed_knowledge(r)
    assert k.root_causes == [] and k.root_cause_category is None
