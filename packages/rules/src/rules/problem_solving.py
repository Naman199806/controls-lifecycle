"""Deterministic problem-solving rules for 3D and 8D reports (brief 89).

A report is a set of disciplines (3D: D1-D3, 8D: D0-D8) plus the root cause work (5-Why, fishbone with
the 6M categories, is / is-not, and the root cause statements with their evidence). This module holds:

* the report shape (pydantic models) and the standard layout of each kind, with the required fields;
* ``check_report``: whether a report may go to review. It may not with a discipline missing a required
  field, no root cause or a root cause without evidence, a permanent (long-term) action without an owner
  or a due date, or no verification step. 5-Why and fishbone structure problems block too;
* ``validate_five_why`` (every why has evidence or is marked a hypothesis; the root may not be one),
  ``validate_fishbone`` (6M, accepted causes carry evidence) and ``validate_is_is_not``;
* ``check_recurrence``: the same machine with the same fault code (or root cause category) inside a
  window means a recurrence, and a 3D should become an 8D;
* ``confirmed_knowledge``: what an approved report teaches (evidenced root causes, permanent fixes).

AI drafts text and suggests candidate causes elsewhere (ai.features.problem_report); nothing here calls a
model, reads the clock or touches I/O, and nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

POLICY_VERSION = "problem-solving-1.0"
SOURCE = ("8D: Ford Motor Company, Team Oriented Problem Solving (TOPS 8D, 1987); VDA, Das gemeinsame "
          "8D-Verfahren (2018); AIAG CQI-20 Effective Problem Solving (2018). 3D: the short containment form "
          "of the same method (problem, containment, root cause and corrective action). 5-Why: T. Ohno, Toyota "
          "Production System (1988). Fishbone / 6M: K. Ishikawa, Guide to Quality Control (1976).")
DEFAULT_WINDOW_DAYS = 90
MAX_WINDOW_DAYS = 730
MAX_WHYS = 7
MAX_TEXT = 4000
MAX_ITEMS = 50

Kind = Literal["3d", "8d"]
DKey = Literal["D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"]
SixM = Literal["man", "machine", "method", "material", "measurement", "environment"]
SIX_M: tuple[str, ...] = ("man", "machine", "method", "material", "measurement", "environment")
EvidenceKind = Literal["incident", "event", "action", "part", "downtime", "kpi", "measurement", "photo", "manual", "report",
                       "document", "hypothesis"]


class ProblemSolvingInputError(ValueError):
    """An input these rules cannot use (unknown kind, window out of range). The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- the report shape -------------------------------------------------------------------------

class Evidence(_M):
    """What a statement rests on: an incident event, action, part, downtime, KPI, manual page, past report.
    ``hypothesis`` is not evidence; it marks a statement nobody has checked yet."""
    kind: EvidenceKind
    ref: str = Field(default="", max_length=200)
    label: str = Field(default="", max_length=300)


def _real(evidence: Sequence[Evidence]) -> list[Evidence]:
    return [e for e in evidence if e.kind != "hypothesis"]


class TeamMember(_M):
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(default="", max_length=100)
    user_id: Optional[str] = Field(default=None, max_length=64)


class ReportAction(_M):
    """A containment, corrective or preventive action. ``term`` long = permanent. Containment is short-term.
    Long-term items may link to an improvement proposal (brief 78, money from rules.payback only) and parts."""
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=300)
    kind: Literal["containment", "corrective", "preventive"]
    term: Literal["short", "long"]
    owner: Optional[str] = Field(default=None, max_length=200)
    due_on: Optional[date] = None
    status: Literal["open", "done", "cancelled"] = "open"
    incident_action_id: Optional[str] = Field(default=None, max_length=64)
    proposal_id: Optional[str] = Field(default=None, max_length=64)
    part_ids: list[str] = Field(default_factory=list, max_length=20)
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _containment_is_short(self) -> "ReportAction":
        if self.kind == "containment" and self.term != "short":
            raise ValueError("containment is short-term; a permanent fix is a corrective or preventive action")
        return self


class Discipline(_M):
    text: dict[str, str] = Field(default_factory=dict)
    team: list[TeamMember] = Field(default_factory=list, max_length=MAX_ITEMS)
    actions: list[ReportAction] = Field(default_factory=list, max_length=MAX_ITEMS)
    evidence: list[Evidence] = Field(default_factory=list, max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _bounded(self) -> "Discipline":
        for k, v in self.text.items():
            if len(k) > 64 or len(v) > MAX_TEXT:
                raise ValueError(f"field {k[:64]!r} is longer than {MAX_TEXT} characters")
        return self


class Why(_M):
    text: str = Field(default="", max_length=1000)
    evidence: list[Evidence] = Field(default_factory=list, max_length=20)
    hypothesis: bool = False


class FiveWhy(_M):
    problem: str = Field(default="", max_length=1000)
    whys: list[Why] = Field(default_factory=list, max_length=MAX_WHYS)


class Cause(_M):
    id: str = Field(min_length=1, max_length=64)
    category: SixM
    text: str = Field(min_length=1, max_length=500)
    evidence: list[Evidence] = Field(default_factory=list, max_length=20)
    status: Literal["suggested", "accepted", "rejected"] = "accepted"
    origin: Literal["person", "ai", "confirmed"] = "person"
    note: str = Field(default="", max_length=500)


class Fishbone(_M):
    effect: str = Field(default="", max_length=500)
    causes: list[Cause] = Field(default_factory=list, max_length=60)


class IsIsNot(_M):
    dimension: Literal["what", "where", "when", "how_much"]
    is_: str = Field(default="", max_length=500)
    is_not: str = Field(default="", max_length=500)


class RootCause(_M):
    statement: str = Field(min_length=1, max_length=1000)
    category: SixM
    kind: Literal["occurrence", "escape"] = "occurrence"
    evidence: list[Evidence] = Field(default_factory=list, max_length=20)


class Rca(_M):
    five_why: Optional[FiveWhy] = None
    fishbone: Fishbone = Field(default_factory=Fishbone)
    is_is_not: list[IsIsNot] = Field(default_factory=list, max_length=4)
    root_causes: list[RootCause] = Field(default_factory=list, max_length=10)


class FieldSpec(_M):
    key: str
    label: str
    required: bool = True
    hint: str = ""


class DisciplineSpec(_M):
    key: DKey
    title: str
    fields: tuple[FieldSpec, ...] = ()
    help: str = ""


def _f(key: str, label: str, required: bool = True, hint: str = "") -> FieldSpec:
    return FieldSpec(key=key, label=label, required=required, hint=hint)


_PROBLEM = (_f("what", "What", hint="What failed, on which part or product"),
            _f("where", "Where", hint="Machine, station, line"),
            _f("when", "When", hint="Date, shift, phase of the cycle"),
            _f("how_much", "How much", hint="Downtime, scrap, stops, people affected"))

LAYOUTS: dict[str, tuple[DisciplineSpec, ...]] = {
    "3d": (
        DisciplineSpec(key="D1", title="Problem description", fields=_PROBLEM),
        DisciplineSpec(key="D2", title="Containment", fields=(
            _f("containment", "Containment", hint="What was done to protect the customer and the line now"),),
            help="A containment action in the list also satisfies this discipline."),
        DisciplineSpec(key="D3", title="Root cause and corrective action", fields=(
            _f("root_cause", "Root cause"), _f("corrective_action", "Corrective action"),
            _f("verification", "Verification", hint="How you will know the fix works"))),
    ),
    "8d": (
        DisciplineSpec(key="D0", title="Plan and emergency response", fields=(
            _f("emergency_response", "Emergency response"), _f("plan", "Plan", required=False))),
        DisciplineSpec(key="D1", title="Team", help="At least one member; name a leader."),
        DisciplineSpec(key="D2", title="Problem (is / is not)", fields=_PROBLEM,
                       help="Fill the is / is-not table in the root cause tools."),
        DisciplineSpec(key="D3", title="Interim containment", fields=(_f("containment", "Containment"),),
                       help="A containment action in the list also satisfies this discipline."),
        DisciplineSpec(key="D4", title="Root cause (occurrence and escape)", fields=(
            _f("occurrence_root_cause", "Why it happened"), _f("escape_root_cause", "Why it was not detected"))),
        DisciplineSpec(key="D5", title="Permanent corrective actions chosen", fields=(
            _f("chosen_actions", "Chosen actions and why"),), help="At least one long-term action."),
        DisciplineSpec(key="D6", title="Implemented and validated", fields=(
            _f("implementation", "Implementation"), _f("validation", "Validation", hint="Evidence the fix works"))),
        DisciplineSpec(key="D7", title="Prevent recurrence", fields=(
            _f("pm_change", "PM change", required=False), _f("standard_work", "Standard work", required=False),
            _f("design_change", "Design change", required=False), _f("lessons_learned", "Lessons learned")),
            help="At least one of PM change, standard work or design change."),
        DisciplineSpec(key="D8", title="Closure and recognition", fields=(
            _f("closure", "Closure"), _f("recognition", "Recognition", required=False))),
    ),
}
VERIFICATION = {"3d": ("D3", "verification"), "8d": ("D6", "validation")}
CONTAINMENT = {"3d": "D2", "8d": "D3"}
ROOT_CAUSE_DISCIPLINE = {"3d": "D3", "8d": "D4"}
PREVENTION_FIELDS = ("pm_change", "standard_work", "design_change")


def layout(kind: str) -> tuple[DisciplineSpec, ...]:
    if kind not in LAYOUTS:
        raise ProblemSolvingInputError(f"kind must be 3d or 8d, not {kind!r}", field="kind")
    return LAYOUTS[kind]


class Report(_M):
    kind: Kind
    disciplines: dict[DKey, Discipline] = Field(default_factory=dict)
    rca: Rca = Field(default_factory=Rca)

    @model_validator(mode="after")
    def _keys_match_kind(self) -> "Report":
        allowed = {d.key for d in LAYOUTS[self.kind]}
        extra = sorted(set(self.disciplines) - allowed)
        if extra:
            raise ValueError(f"a {self.kind.upper()} has no {', '.join(extra)}")
        for k in allowed:
            self.disciplines.setdefault(k, Discipline())
        return self

    def actions(self) -> list[ReportAction]:
        return [a for d in layout(self.kind) for a in self.disciplines[d.key].actions]


def empty_report(kind: str) -> Report:
    layout(kind)
    return Report(kind=kind)  # type: ignore[arg-type]


# ---- completeness ------------------------------------------------------------------------------

class Issue(_M):
    code: str
    message: str
    discipline: Optional[str] = None
    field: Optional[str] = None
    blocking: bool = True


class CheckResult(_M):
    ready: bool
    issues: list[Issue]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


def _blank(v: Optional[str]) -> bool:
    return not (v or "").strip()


def validate_five_why(fw: FiveWhy) -> list[Issue]:
    """Every why has evidence or is marked a hypothesis; the last why (the root) must rest on evidence."""
    out: list[Issue] = []
    if _blank(fw.problem):
        out.append(Issue(code="missing_field", field="problem", message="5-Why: state the problem first"))
    if not fw.whys:
        return out + [Issue(code="empty_five_why", field="whys", message="5-Why: add at least one why")]
    last = len(fw.whys) - 1
    for i, w in enumerate(fw.whys):
        f = f"whys[{i}]"
        if _blank(w.text):
            out.append(Issue(code="missing_field", field=f, message=f"5-Why: why {i + 1} is empty"))
            continue
        if _real(w.evidence):
            continue
        if not w.hypothesis:
            out.append(Issue(code="why_without_evidence", field=f,
                             message=f"5-Why: why {i + 1} needs evidence or must be marked a hypothesis"))
        elif i == last:
            out.append(Issue(code="root_cause_on_hypothesis", field=f,
                             message="5-Why: the last why is still a hypothesis; check it and attach evidence"))
    return out


def validate_fishbone(fb: Fishbone) -> list[Issue]:
    """6M categories (enforced by the model), unique cause ids, accepted causes linked to evidence."""
    out: list[Issue] = []
    if fb.causes and _blank(fb.effect):
        out.append(Issue(code="missing_field", field="effect", message="Fishbone: state the effect (the problem)"))
    seen: set[str] = set()
    for c in fb.causes:
        if c.id in seen:
            out.append(Issue(code="duplicate_cause_id", field=f"causes[{c.id}]",
                             message=f"Fishbone: two causes share the id {c.id}"))
        seen.add(c.id)
        if c.status == "accepted" and not _real(c.evidence):
            out.append(Issue(code="accepted_cause_without_evidence", field=f"causes[{c.id}]",
                             message=f"Fishbone: accepted cause \"{c.text[:60]}\" needs evidence"))
    return out


def fishbone_by_category(fb: Fishbone) -> dict[str, list[Cause]]:
    return {m: [c for c in fb.causes if c.category == m] for m in SIX_M}


def validate_is_is_not(rows: Sequence[IsIsNot]) -> list[Issue]:
    return [Issue(code="missing_field", field=f"is_is_not[{r.dimension}]",
                  message=f"Is / is not: fill both sides for {r.dimension.replace('_', ' ')}")
            for r in rows if _blank(r.is_) or _blank(r.is_not)]


def check_report(report: Report) -> CheckResult:
    """Whether the report may go to review, with every reason it may not (and non-blocking warnings)."""
    kind = report.kind
    issues: list[Issue] = []
    for spec in layout(kind):
        d = report.disciplines[spec.key]
        for f in spec.fields:
            if not f.required or not _blank(d.text.get(f.key)):
                continue
            if spec.key == CONTAINMENT[kind] and f.key == "containment" and any(
                    a.kind == "containment" and a.status != "cancelled" for a in d.actions):
                continue
            issues.append(Issue(code="missing_field", discipline=spec.key, field=f.key,
                                message=f"{spec.key} {spec.title}: {f.label} is required"))
    if kind == "8d":
        if not report.disciplines["D1"].team:
            issues.append(Issue(code="missing_team", discipline="D1", field="team", message="D1 Team: add the team"))
        if not any(a.term == "long" and a.status != "cancelled" for a in report.disciplines["D5"].actions):
            issues.append(Issue(code="no_permanent_action", discipline="D5", field="actions",
                                message="D5: choose at least one permanent (long-term) corrective action"))
        d7 = report.disciplines["D7"].text
        if all(_blank(d7.get(k)) for k in PREVENTION_FIELDS):
            issues.append(Issue(code="no_recurrence_prevention", discipline="D7", field="pm_change",
                                message="D7: add a PM change, a standard work change or a design change"))
    vd, vf = VERIFICATION[kind]
    if _blank(report.disciplines[vd].text.get(vf)):
        issues.append(Issue(code="no_verification", discipline=vd, field=vf,
                            message="Add a verification step: how you will know the fix works"))
    for a in report.actions():
        if a.term != "long" or a.status == "cancelled":
            continue
        if _blank(a.owner):
            issues.append(Issue(code="permanent_action_missing_owner", field=f"actions[{a.id}]",
                                message=f"Permanent action \"{a.title[:60]}\" needs an owner"))
        if a.due_on is None:
            issues.append(Issue(code="permanent_action_missing_due", field=f"actions[{a.id}]",
                                message=f"Permanent action \"{a.title[:60]}\" needs a due date"))
    rd = ROOT_CAUSE_DISCIPLINE[kind]
    if not report.rca.root_causes:
        issues.append(Issue(code="no_root_cause", discipline=rd, field="root_causes",
                            message="Record the root cause in the root cause tools, with its evidence"))
    for i, rc in enumerate(report.rca.root_causes):
        if not _real(rc.evidence):
            issues.append(Issue(code="root_cause_without_evidence", discipline=rd, field=f"root_causes[{i}]",
                                message=f"Root cause \"{rc.statement[:60]}\" has no evidence"))
    if report.rca.five_why is not None:
        issues += validate_five_why(report.rca.five_why)
    issues += validate_fishbone(report.rca.fishbone)
    issues += validate_is_is_not(report.rca.is_is_not)
    pending = [c for c in report.rca.fishbone.causes if c.status == "suggested"]
    if pending:
        issues.append(Issue(code="pending_suggestion", field="causes", blocking=False,
                            message=f"{len(pending)} suggested cause(s) not yet accepted or rejected"))
    return CheckResult(ready=not any(i.blocking for i in issues), issues=issues)


def open_long_term_actions(report: Report) -> list[ReportAction]:
    return [a for a in report.actions() if a.term == "long" and a.status == "open"]


# ---- recurrence --------------------------------------------------------------------------------

class Occurrence(_M):
    id: str
    machine_id: Optional[str] = None
    fault_code: Optional[str] = None
    root_cause_category: Optional[str] = None
    started_at: datetime
    title: str = ""


class RecurrenceMatch(_M):
    id: str
    started_at: datetime
    days_before: float
    reason: str
    title: str = ""


class Recurrence(_M):
    recurring: bool
    matches: list[RecurrenceMatch]
    suggest_kind: Optional[Kind] = None
    window_days: int
    message: str
    policy_version: str = POLICY_VERSION


def _code(v: Optional[str]) -> str:
    return (v or "").strip().casefold()


def check_recurrence(current: Occurrence, history: Sequence[Occurrence], *, kind: str,
                     window_days: int = DEFAULT_WINDOW_DAYS) -> Recurrence:
    """Earlier occurrences on the same machine with the same fault code (or the same root cause category)
    within ``window_days`` before this one. A recurring 3D should become an 8D."""
    layout(kind)
    if not (1 <= window_days <= MAX_WINDOW_DAYS):
        raise ProblemSolvingInputError(f"window_days must be 1 to {MAX_WINDOW_DAYS}", field="window_days")
    matches: list[RecurrenceMatch] = []
    if current.machine_id:
        since = current.started_at - timedelta(days=window_days)
        seen: set[str] = set()
        for h in sorted(history, key=lambda o: o.started_at, reverse=True):
            if h.id == current.id or h.id in seen or h.machine_id != current.machine_id:
                continue
            if not (since <= h.started_at <= current.started_at):
                continue
            reason = None
            if _code(current.fault_code) and _code(h.fault_code) == _code(current.fault_code):
                reason = "same machine and fault code"
            elif current.root_cause_category and h.root_cause_category == current.root_cause_category:
                reason = "same machine and root cause category"
            if reason:
                seen.add(h.id)
                matches.append(RecurrenceMatch(id=h.id, started_at=h.started_at, reason=reason, title=h.title,
                                               days_before=round((current.started_at - h.started_at)
                                                                 .total_seconds() / 86400, 1)))
    recurring = bool(matches)
    suggest = "8d" if recurring and kind == "3d" else None
    if not recurring:
        msg = f"No earlier occurrence on this machine in the last {window_days} days."
    else:
        n = len(matches)
        msg = (f"Seen {n} time{'' if n == 1 else 's'} before on this machine in the last {window_days} days"
               + ("; a recurring problem calls for an 8D instead of a 3D." if suggest else "."))
    return Recurrence(recurring=recurring, matches=matches, suggest_kind=suggest, window_days=window_days, message=msg)


# ---- learning loop -------------------------------------------------------------------------------

class ConfirmedKnowledge(_M):
    root_causes: list[RootCause]
    root_cause_category: Optional[SixM] = None
    permanent_fixes: list[str]


def confirmed_knowledge(report: Report) -> ConfirmedKnowledge:
    """What an approved report teaches: its evidenced root causes and its permanent fixes."""
    causes = [rc for rc in report.rca.root_causes if _real(rc.evidence)]
    fixes = [a.title for a in report.actions() if a.term == "long" and a.status != "cancelled"]
    return ConfirmedKnowledge(root_causes=causes, root_cause_category=causes[0].category if causes else None,
                              permanent_fixes=fixes)


__all__ = [
    "CONTAINMENT", "DEFAULT_WINDOW_DAYS", "LAYOUTS", "MAX_WHYS", "MAX_WINDOW_DAYS", "POLICY_VERSION", "SIX_M",
    "SOURCE", "VERIFICATION", "Cause", "CheckResult", "ConfirmedKnowledge", "Discipline", "DisciplineSpec",
    "Evidence", "FieldSpec", "FiveWhy", "Fishbone", "IsIsNot", "Issue", "Occurrence", "ProblemSolvingInputError",
    "Rca", "Recurrence", "RecurrenceMatch", "Report", "ReportAction", "RootCause", "TeamMember", "Why",
    "check_recurrence", "check_report", "confirmed_knowledge", "empty_report", "fishbone_by_category", "layout",
    "open_long_term_actions", "validate_five_why", "validate_fishbone", "validate_is_is_not",
]
