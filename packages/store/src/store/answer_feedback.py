"""Answer accuracy (brief 120): answers shown with their checked citations, tech verdicts, accuracy per line.

* ``record_answer``: one answer shown to a person, with its citations and the result of ``rules.answer_checks``
  (computed by the caller; this module never judges a citation). The machine's line is copied for the roll-up.
* ``give_feedback``: right | wrong | partly, with an optional "what was wrong". One verdict per person per answer
  (a second one replaces the first). A "wrong" with a reason on a machine's answer is filed as a correction for
  review on the machine's knowledge page (brief 106 ``knowledge_suggestion``, section "known_issues"); a person
  accepts or rejects it there. Nothing is written to the knowledge page without that decision.
* ``marked_wrong``: whether the same answer (same question key and answer hash) was marked wrong before, so the
  caller does not offer it again unchanged.
* ``accuracy_rollup``: per line and week, recomputed from the answers and the latest verdict on each answer.

Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional, Sequence
from uuid import UUID

from . import library
from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

FEATURES = ("troubleshoot", "fault_trace", "voice", "chat", "line_assistant", "copilot")
VERDICTS = ("right", "wrong", "partly")
CORRECTION_SECTION = "known_issues"
MAX_QUESTION = 2000
MAX_ANSWER = 20000
MAX_WHAT_WRONG = 2000
MAX_WEEKS = 104
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class AnswerIn:
    feature: str
    machine_id: Optional[UUID]
    question: str
    answer_text: str
    citations: list[dict[str, Any]]
    checks: dict[str, Any]
    checks_version: str
    citation_count: int
    verified_count: int
    all_verified: bool
    changes_machine: bool
    question_key: str
    answer_hash: str
    period: date
    request_id: Optional[str] = None


@dataclass(frozen=True)
class AnswerRecord:
    id: UUID
    feature: str
    machine_id: Optional[UUID]
    line_id: Optional[UUID]
    question: str
    answer_text: str
    citations: list[dict[str, Any]]
    checks: dict[str, Any]
    checks_version: str
    citation_count: int
    verified_count: int
    all_verified: bool
    changes_machine: bool
    question_key: str
    answer_hash: str
    period: date
    request_id: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime
    verdict: Optional[str] = None            # latest verdict from anyone
    my_verdict: Optional[str] = None         # the caller's own verdict


@dataclass(frozen=True)
class Feedback:
    id: UUID
    answer_id: UUID
    verdict: str
    what_wrong: Optional[str]
    suggestion_id: Optional[UUID]
    created_by: UUID
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class WrongBefore:
    answer_id: UUID
    feedback_id: UUID
    what_wrong: Optional[str]
    at: datetime


@dataclass(frozen=True)
class RollupRow:
    line_id: UUID
    period: date
    answers: int
    all_verified: int
    rated: int
    right: int
    wrong: int
    partly: int
    updated_at: Optional[datetime] = None


@dataclass(frozen=True)
class FeedbackResult:
    feedback: Feedback
    answer: AnswerRecord
    correction: Optional[library.Suggestion] = None
    rollup: Optional[RollupRow] = field(default=None)


_A_COLS = ("id, feature, machine_id, line_id, question, answer_text, citations, checks, checks_version, citation_count, "
           "verified_count, all_verified, changes_machine, question_key, answer_hash, period, request_id, created_by, "
           "created_at")
_F_COLS = "id, answer_id, verdict, what_wrong, suggestion_id, created_by, created_at, updated_at"
_R_COLS = 'line_id, period, answers, all_verified, rated, "right" as right_, wrong, partly, updated_at'
_LATEST = ("(select f.verdict from answer_feedback f where f.answer_id = answer_record.id "
           "order by f.updated_at desc, f.id desc limit 1)")
_MINE = "(select f.verdict from answer_feedback f where f.answer_id = answer_record.id and f.created_by = :_me)"


def _map_a(r: Any) -> AnswerRecord:
    return AnswerRecord(id=r.id, feature=r.feature, machine_id=r.machine_id, line_id=r.line_id, question=r.question,
                        answer_text=r.answer_text, citations=_json(r.citations, []), checks=_json(r.checks, {}),
                        checks_version=r.checks_version, citation_count=r.citation_count,
                        verified_count=r.verified_count, all_verified=r.all_verified,
                        changes_machine=r.changes_machine, question_key=r.question_key, answer_hash=r.answer_hash,
                        period=r.period, request_id=r.request_id, created_by=r.created_by, created_at=r.created_at,
                        verdict=getattr(r, "verdict", None), my_verdict=getattr(r, "my_verdict", None))


def _map_f(r: Any) -> Feedback:
    return Feedback(id=r.id, answer_id=r.answer_id, verdict=r.verdict, what_wrong=r.what_wrong,
                    suggestion_id=r.suggestion_id, created_by=r.created_by, created_at=r.created_at,
                    updated_at=r.updated_at)


def _map_r(r: Any) -> RollupRow:
    return RollupRow(line_id=r.line_id, period=r.period, answers=r.answers, all_verified=r.all_verified,
                     rated=r.rated, right=r.right_, wrong=r.wrong, partly=r.partly, updated_at=r.updated_at)


# ---- answers -------------------------------------------------------------------------------------

def _text(v: Optional[str], name: str, limit: int) -> str:
    t = (v or "").strip()
    if not t:
        raise _bad(name, f"{name.replace('_', ' ')} is required")
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} is longer than {limit} characters", limit=limit)
    return t


def record_answer(s: TenantSession, a: AnswerIn) -> AnswerRecord:
    """Store one answer as shown, with its checks, and refresh the line's week in the roll-up."""
    if a.feature not in FEATURES:
        raise _bad("feature", f"feature must be one of {', '.join(FEATURES)}")
    for name in ("question_key", "answer_hash"):
        if not _HEX64.match(getattr(a, name) or ""):
            raise _bad(name, f"{name.replace('_', ' ')} must be a sha256 hex digest")
    if not (0 <= a.verified_count <= a.citation_count):
        raise _bad("verified_count", "verified count must be between 0 and the citation count")
    if not isinstance(a.citations, list) or not isinstance(a.checks, dict):
        raise _bad("citations", "citations must be a list and checks an object")
    line_id = None
    if a.machine_id is not None:
        m = one_or_none(s, "select line_id from machine where id = :id", id=a.machine_id)
        if m is None:
            raise StoreNotFound(f"machine {a.machine_id} not found", details={"table": "machine"})
        line_id = m.line_id
    period = _monday(a.period)
    r = one_or_none(
        s, f"insert into answer_record (id, tenant_id, feature, machine_id, line_id, question, answer_text, citations, "
           "checks, checks_version, citation_count, verified_count, all_verified, changes_machine, question_key, "
           "answer_hash, period, request_id, created_by) values (:id, :t, :f, :m, :l, :q, :ans, cast(:c as jsonb), "
           "cast(:k as jsonb), :v, :cc, :vc, :av, :cm, :qk, :ah, :p, :rid, :u) "
           f"returning {_A_COLS}",
        id=uuid7(), t=s.tenant_id, f=a.feature, m=a.machine_id, l=line_id,
        q=_text(a.question, "question", MAX_QUESTION), ans=_text(a.answer_text, "answer_text", MAX_ANSWER),
        c=json.dumps(a.citations, default=str), k=json.dumps(a.checks, default=str), v=(a.checks_version or "")[:64],
        cc=a.citation_count, vc=a.verified_count, av=bool(a.all_verified), cm=bool(a.changes_machine),
        qk=a.question_key, ah=a.answer_hash, p=period, rid=(a.request_id or None) and a.request_id[:64], u=s.user_id)
    if line_id is not None:
        refresh_rollup(s, line_id, period)
    return _map_a(r)


def get_answer(s: TenantSession, answer_id: UUID) -> AnswerRecord:
    r = one_or_none(s, f"select {_A_COLS}, {_LATEST} as verdict, {_MINE} as my_verdict from answer_record "
                       "where id = :id", id=answer_id, _me=s.user_id)
    if r is None:
        raise StoreNotFound(f"answer {answer_id} not found", details={"table": "answer_record", "id": str(answer_id)})
    return _map_a(r)


def list_answers(s: TenantSession, *, machine_id: Optional[UUID] = None, line_id: Optional[UUID] = None,
                 verdict: Optional[str] = None, cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[AnswerRecord]:
    where, params = [], {"_me": s.user_id}
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if line_id is not None:
        where.append("line_id = :l")
        params["l"] = line_id
    if verdict is not None:
        if verdict not in VERDICTS:
            raise _bad("verdict", f"verdict must be one of {', '.join(VERDICTS)}")
        where.append(f"{_LATEST} = :vd")
        params["vd"] = verdict
    return paged_by_id(s, "answer_record",
                       f"select {_A_COLS}, {_LATEST} as verdict, {_MINE} as my_verdict from answer_record",
                       where, params, cursor, limit, _map_a)


def marked_wrong(s: TenantSession, question_key: str, answer_hash: str) -> Optional[WrongBefore]:
    """The latest 'wrong' verdict on an earlier answer with the same question and the same answer, if any."""
    r = one_or_none(s, "select f.id, f.answer_id, f.what_wrong, f.updated_at from answer_feedback f "
                       "join answer_record a on a.id = f.answer_id "
                       "where a.question_key = :q and a.answer_hash = :h and f.verdict = 'wrong' "
                       "order by f.updated_at desc, f.id desc limit 1", q=question_key, h=answer_hash)
    if r is None:
        return None
    return WrongBefore(answer_id=r.answer_id, feedback_id=r.id, what_wrong=r.what_wrong, at=r.updated_at)


# ---- feedback ------------------------------------------------------------------------------------

def _correction_text(a: AnswerRecord, what_wrong: str) -> str:
    q = " ".join(a.question.split())
    q = q if len(q) <= 300 else q[:297] + "..."
    ans = " ".join(a.answer_text.split())
    ans = ans if len(ans) <= 600 else ans[:597] + "..."
    txt = f"Correction from a technician on the answer to \"{q}\": {what_wrong.strip()} (the answer said: {ans})"
    return txt[:2000]


def give_feedback(s: TenantSession, answer_id: UUID, verdict: str, what_wrong: Optional[str] = None) -> FeedbackResult:
    """Record (or replace) the caller's verdict. A 'wrong' with a reason on a machine's answer files a correction
    for review on the machine's knowledge page."""
    if verdict not in VERDICTS:
        raise _bad("verdict", f"verdict must be one of {', '.join(VERDICTS)}")
    if s.user_id is None:
        raise _bad("created_by", "a person gives feedback; sign in first")
    reason = " ".join((what_wrong or "").split()) or None
    if reason is not None and len(reason) > MAX_WHAT_WRONG:
        raise _bad("what_wrong", f"what was wrong is longer than {MAX_WHAT_WRONG} characters", limit=MAX_WHAT_WRONG)
    answer = get_answer(s, answer_id)                    # 404 for another tenant's answer
    r = one_or_none(
        s, "insert into answer_feedback (id, tenant_id, answer_id, verdict, what_wrong, created_by) "
           "values (:id, :t, :a, :v, :w, :u) on conflict (answer_id, created_by) do update set verdict = excluded.verdict, "
           f"what_wrong = excluded.what_wrong, updated_at = now() returning {_F_COLS}",
        id=uuid7(), t=s.tenant_id, a=answer_id, v=verdict, w=reason, u=s.user_id)
    fb = _map_f(r)
    correction = None
    if verdict == "wrong" and reason and answer.machine_id is not None and fb.suggestion_id is None:
        cites = [{"kind": "answer", "id": str(answer.id), "label": f"{answer.feature.replace('_', ' ')} answer "
                                                                   f"marked wrong"}]
        made = library.add_suggestions(s, [library.SuggestionIn(
            machine_id=answer.machine_id, section=CORRECTION_SECTION, text=_correction_text(answer, reason),
            cites=cites, source_key=f"answer-feedback:{fb.id}", model=None)])
        if made:
            correction = made[0]
            execute(s, "update answer_feedback set suggestion_id = :sg where id = :id", sg=correction.id, id=fb.id)
            fb = Feedback(**{**fb.__dict__, "suggestion_id": correction.id})
    roll = refresh_rollup(s, answer.line_id, answer.period) if answer.line_id is not None else None
    return FeedbackResult(feedback=fb, answer=get_answer(s, answer_id), correction=correction, rollup=roll)


def list_feedback(s: TenantSession, answer_id: UUID) -> list[Feedback]:
    require_visible(s, "answer_record", answer_id)
    return [_map_f(r) for r in rows(s, f"select {_F_COLS} from answer_feedback where answer_id = :a "
                                       "order by updated_at desc, id desc limit 200", a=answer_id)]


# ---- roll-up -------------------------------------------------------------------------------------

def refresh_rollup(s: TenantSession, line_id: UUID, period: date) -> RollupRow:
    """Recompute one line's week from the answers and the latest verdict on each."""
    p = _monday(period)
    r = one_or_none(
        s, "with a as (select r.all_verified, (select f.verdict from answer_feedback f where f.answer_id = r.id "
           "order by f.updated_at desc, f.id desc limit 1) as v from answer_record r "
           "where r.line_id = :l and r.period = :p) "
           "insert into accuracy_rollup (id, tenant_id, line_id, period, answers, all_verified, rated, \"right\", "
           "wrong, partly) select :id, :t, :l, :p, count(*), count(*) filter (where all_verified), count(v), "
           "count(*) filter (where v = 'right'), count(*) filter (where v = 'wrong'), "
           "count(*) filter (where v = 'partly') from a "
           "on conflict (tenant_id, line_id, period) do update set answers = excluded.answers, "
           "all_verified = excluded.all_verified, rated = excluded.rated, \"right\" = excluded.\"right\", "
           f"wrong = excluded.wrong, partly = excluded.partly, updated_at = now() returning {_R_COLS}",
        id=uuid7(), t=s.tenant_id, l=line_id, p=p)
    return _map_r(r)


def accuracy_rollup(s: TenantSession, line_id: UUID, *, since: Optional[date] = None,
                    until: Optional[date] = None) -> list[RollupRow]:
    """A line's weeks, oldest first (at most ``MAX_WEEKS``)."""
    require_visible(s, "line", line_id)
    where, params = ["line_id = :l"], {"l": line_id, "n": MAX_WEEKS}
    if since is not None:
        where.append("period >= :since")
        params["since"] = _monday(since)
    if until is not None:
        where.append("period <= :until")
        params["until"] = until
    got = rows(s, f"select {_R_COLS} from accuracy_rollup where {' and '.join(where)} "
                  "order by period desc limit :n", **params)
    return [_map_r(r) for r in reversed(got)]


__all__ = [
    "AnswerIn", "AnswerRecord", "CORRECTION_SECTION", "FEATURES", "Feedback", "FeedbackResult", "RollupRow",
    "VERDICTS", "WrongBefore", "accuracy_rollup", "get_answer", "give_feedback", "list_answers", "list_feedback",
    "marked_wrong", "record_answer", "refresh_rollup",
]
