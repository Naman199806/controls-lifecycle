"""Answer accuracy store (brief 120) against a real Postgres with RLS. Skipped without a DB."""
from __future__ import annotations

import hashlib
import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import library, lines, machines, plants
from store import answer_feedback as af
from store.errors import StoreInvalidInput, StoreNotFound

WEEK = date(2026, 12, 7)          # a Monday


def h(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()


def a_machine(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Accuracy plant {tag}")
    ln = lines.create(s, p.id, f"Capper line {tag}")
    m = machines.create(s, ln.id, "Capper 1")
    return ln, m


def answer(machine_id, *, q="why e21", text_="Clear the starwheel.", verified=True, cc=2, period=WEEK,
           feature="troubleshoot"):
    return af.AnswerIn(feature=feature, machine_id=machine_id, question=q, answer_text=text_,
                       citations=[{"id": "manual:d:p12", "kind": "manual"}, {"id": "Main/Faults rung 1"}][:cc],
                       checks={"all_verified": verified, "results": []}, checks_version="answer-checks-1.0.0",
                       citation_count=cc, verified_count=cc if verified else max(0, cc - 1), all_verified=verified,
                       changes_machine=True, question_key=h(q), answer_hash=h(q + text_), period=period)


def test_record_answer_copies_the_line_and_rolls_up(a):
    with a() as s:
        ln, m = a_machine(s)
        r = af.record_answer(s, answer(m.id, period=date(2026, 12, 9)))
        assert (r.line_id, r.period, r.citation_count, r.verified_count, r.all_verified) == (ln.id, WEEK, 2, 2, True)
        assert r.citations[0]["id"] == "manual:d:p12" and r.checks["all_verified"] is True
        r2 = af.record_answer(s, answer(m.id, verified=False))
        roll = af.accuracy_rollup(s, ln.id)
        assert [(x.period, x.answers, x.all_verified, x.rated) for x in roll] == [(WEEK, 2, 1, 0)]
        got = af.get_answer(s, r.id)
        assert got.verdict is None and got.my_verdict is None
        assert [x.id for x in af.list_answers(s, machine_id=m.id).items] == [r.id, r2.id]
        assert [x.id for x in af.list_answers(s, line_id=ln.id, limit=1).items] == [r.id]


def test_record_answer_validates(a):
    with a() as s:
        _, m = a_machine(s)
        with pytest.raises(StoreInvalidInput):
            af.record_answer(s, af.AnswerIn(**{**answer(m.id).__dict__, "feature": "nope"}))
        with pytest.raises(StoreInvalidInput):
            af.record_answer(s, af.AnswerIn(**{**answer(m.id).__dict__, "question_key": "short"}))
        with pytest.raises(StoreInvalidInput):
            af.record_answer(s, af.AnswerIn(**{**answer(m.id).__dict__, "verified_count": 3}))
        with pytest.raises(StoreInvalidInput):
            af.record_answer(s, af.AnswerIn(**{**answer(m.id).__dict__, "question": "  "}))
        with pytest.raises(StoreNotFound):
            af.record_answer(s, answer(uuid.uuid4()))
        free = af.record_answer(s, answer(None, feature="chat"))      # an answer with no machine: no roll-up
        assert free.line_id is None


def test_wrong_with_a_reason_files_a_correction_and_blocks_the_same_answer(a):
    with a() as s:
        ln, m = a_machine(s)
        r = af.record_answer(s, answer(m.id))
        assert af.marked_wrong(s, r.question_key, r.answer_hash) is None
        res = af.give_feedback(s, r.id, "wrong", "  The jam sensor is on rung 3, not rung 1. ")
        assert res.feedback.verdict == "wrong" and res.feedback.what_wrong == "The jam sensor is on rung 3, not rung 1."
        assert res.correction is not None and res.feedback.suggestion_id == res.correction.id
        sug = library.get_suggestion(s, res.correction.id)
        assert (sug.machine_id, sug.section, sug.status) == (m.id, "known_issues", "proposed")
        assert "rung 3, not rung 1" in sug.text and sug.cites[0]["kind"] == "answer"
        assert res.answer.verdict == "wrong" and res.answer.my_verdict == "wrong"
        assert (res.rollup.answers, res.rollup.rated, res.rollup.wrong, res.rollup.right) == (1, 1, 1, 0)
        w = af.marked_wrong(s, r.question_key, r.answer_hash)
        assert w is not None and w.answer_id == r.id and "rung 3" in w.what_wrong
        assert af.marked_wrong(s, r.question_key, h("another answer")) is None
        # changing my mind replaces my verdict; the correction stays filed once
        again = af.give_feedback(s, r.id, "wrong", "Still wrong")
        assert again.feedback.id == res.feedback.id and again.correction is None
        assert len(library.list_suggestions(s, m.id)) == 1
        fixed = af.give_feedback(s, r.id, "right")
        assert fixed.feedback.what_wrong is None and fixed.rollup.right == 1 and fixed.rollup.wrong == 0
        assert af.marked_wrong(s, r.question_key, r.answer_hash) is None
        assert len(af.list_feedback(s, r.id)) == 1


def test_wrong_without_a_reason_files_no_correction_and_partly_counts(a):
    with a() as s:
        ln, m = a_machine(s)
        r1 = af.record_answer(s, answer(m.id, q="q1"))
        r2 = af.record_answer(s, answer(m.id, q="q2", verified=False))
        assert af.give_feedback(s, r1.id, "wrong").correction is None
        af.give_feedback(s, r2.id, "partly", "half right")
        roll = af.accuracy_rollup(s, ln.id)[0]
        assert (roll.answers, roll.all_verified, roll.rated, roll.right, roll.wrong, roll.partly) == (2, 1, 2, 0, 1, 1)
        assert [x.id for x in af.list_answers(s, line_id=ln.id, verdict="partly").items] == [r2.id]
        with pytest.raises(StoreInvalidInput):
            af.give_feedback(s, r1.id, "maybe")
        with pytest.raises(StoreInvalidInput):
            af.give_feedback(s, r1.id, "wrong", "x" * 2001)


def test_rollup_weeks_are_ordered_and_bounded(a):
    with a() as s:
        ln, m = a_machine(s)
        for d in (date(2026, 11, 23), date(2026, 11, 30), WEEK):
            af.record_answer(s, answer(m.id, period=d))
        weeks = af.accuracy_rollup(s, ln.id)
        assert [w.period for w in weeks] == [date(2026, 11, 23), date(2026, 11, 30), WEEK]
        assert [w.period for w in af.accuracy_rollup(s, ln.id, since=date(2026, 12, 1))] == [date(2026, 11, 30), WEEK]


def test_answers_feedback_and_rollups_are_tenant_isolated(a, b, tenants):
    with a() as s:
        ln, m = a_machine(s)
        r = af.record_answer(s, answer(m.id))
        af.give_feedback(s, r.id, "wrong", "bad rung")
    with b() as s:
        with pytest.raises(StoreNotFound):
            af.get_answer(s, r.id)
        with pytest.raises(StoreNotFound):
            af.give_feedback(s, r.id, "right")
        with pytest.raises(StoreNotFound):
            af.list_feedback(s, r.id)
        with pytest.raises(StoreNotFound):
            af.accuracy_rollup(s, ln.id)
        with pytest.raises(StoreNotFound):
            af.record_answer(s, answer(m.id))
        assert af.marked_wrong(s, r.question_key, r.answer_hash) is None
        assert af.list_answers(s).items == []
        for t in ("answer_record", "answer_feedback", "accuracy_rollup"):
            assert s.conn.execute(text(f"select count(*) from {t}")).scalar_one() == 0, t
        # writing a row for tenant A from tenant B's session is refused by RLS
        with pytest.raises(Exception):
            s.conn.execute(text("insert into accuracy_rollup (id, tenant_id, line_id, period) "
                                "values (:i, :t, :l, :p)"),
                           {"i": uuid.uuid4(), "t": tenants[0].tenant_id, "l": ln.id, "p": WEEK})
