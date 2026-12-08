"""Deterministic PFMEA rules (brief 94): severity / occurrence / detection, RPN and AIAG-VDA action priority.

* ``action_priority``: the AIAG-VDA FMEA Handbook (2019) action priority table, High / Medium / Low.
  ``rpn`` (S x O x D) is kept for plants that still report it; AP is what ranks the rows.
* ``occurrence_from_data``: occurrence from the real failure rate of the failure mode (failures per year),
  on a fixed, stated scale. Too short a window or no failures: no rating ("not enough data"), never a 1.
* ``detection_from_controls``: detection from the best current detection control, by control type.
* ``severity_from_incident``: a starting severity from the incident severity (line down .. minor). A person
  confirms it; safety and regulatory severities (9-10) are only ever set by a person.
* ``propose_rows``: PFMEA rows proposed from incidents (failure modes) and approved 8D root causes (causes,
  permanent fixes as prevention controls). Engineers edit and approve.
* ``check_row``: whether a row may be approved. ``xlsx_rows``: the standard sheet layout.

Nothing here calls a model, reads the clock or touches I/O.
"""
from __future__ import annotations

from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

POLICY_VERSION = "pfmea-1.0"
SOURCE = ("AIAG & VDA FMEA Handbook, 1st ed. (2019): PFMEA severity, occurrence and detection, Action Priority "
          "(AP) table. RPN = S x O x D: AIAG Potential FMEA Reference Manual, 4th ed. (2008). The occurrence "
          "scale from the observed failure rate and the detection scale by control type are this app's fixed "
          "mappings, stated in rules.pfmea.")
MIN_WINDOW_DAYS_FOR_OCCURRENCE = 180
MAX_TEXT = 1000
MAX_ITEMS = 20

AP = Literal["H", "M", "L"]
ControlKind = Literal[
    # prevention
    "pm_task", "procedure", "design", "training",
    # detection
    "error_proofing", "automatic_stop", "automatic_alarm", "gauge_check", "visual_inspection", "audit", "none",
    "other",
]
DETECTION_BY_CONTROL: dict[str, int] = {
    "error_proofing": 2,       # poka-yoke: the defect cannot leave the station
    "automatic_stop": 3,       # a sensor detects it and stops the machine
    "automatic_alarm": 5,      # a sensor detects it; a person must react to the alarm
    "gauge_check": 6,          # a person measures (sampling)
    "visual_inspection": 7,    # a person looks
    "audit": 8,                # random audit
    "none": 10,                # no detection
}
# (failures per year lower bound, occurrence) highest first
OCCURRENCE_SCALE: tuple[tuple[float, int], ...] = (
    (50, 10), (24, 9), (12, 8), (6, 7), (4, 6), (2, 5), (1, 4), (0.5, 3), (0.0, 2),
)
SEVERITY_FROM_INCIDENT = {1: 7, 2: 6, 3: 5, 4: 4}
COLUMNS: tuple[str, ...] = (
    "Process step", "Function", "Failure mode", "Effect", "S", "Cause", "Prevention controls", "O",
    "Detection controls", "D", "RPN", "AP", "Recommended actions", "Owner", "Due", "Justification",
)


class PfmeaInputError(ValueError):
    """A rating or input these rules cannot use. The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


Rating = Optional[int]


class Control(_M):
    kind: ControlKind = "other"
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class RowAction(_M):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    owner: str = Field(default="", max_length=200)
    due_on: Optional[str] = Field(default=None, max_length=10, description="YYYY-MM-DD")
    status: Literal["open", "done", "cancelled"] = "open"


class PfmeaRow(_M):
    process_step: str = Field(default="", max_length=300)
    function: str = Field(default="", max_length=MAX_TEXT)
    failure_mode: str = Field(default="", max_length=MAX_TEXT)
    effect: str = Field(default="", max_length=MAX_TEXT)
    severity: Rating = Field(default=None, ge=1, le=10)
    cause: str = Field(default="", max_length=MAX_TEXT)
    prevention_controls: list[Control] = Field(default_factory=list, max_length=MAX_ITEMS)
    occurrence: Rating = Field(default=None, ge=1, le=10)
    detection_controls: list[Control] = Field(default_factory=list, max_length=MAX_ITEMS)
    detection: Rating = Field(default=None, ge=1, le=10)
    actions: list[RowAction] = Field(default_factory=list, max_length=MAX_ITEMS)
    justification: str = Field(default="", max_length=MAX_TEXT,
                               description="Why no action is needed (accepted risk), for a High row")


class RowScore(_M):
    rpn: Optional[int]
    action_priority: Optional[AP]
    complete: bool


class PfmeaIssue(_M):
    code: str
    field: str
    message: str


class PfmeaCheckResult(_M):
    ok: bool
    issues: list[PfmeaIssue]


class OccurrenceBasis(_M):
    rating: Rating
    status: Literal["ok", "not_enough_data"]
    failures: int
    window_days: float
    failures_per_year: Optional[float]
    message: str


class DetectionBasis(_M):
    rating: Rating
    status: Literal["ok", "not_enough_data"]
    control: Optional[str]
    message: str


class RowBasis(_M):
    occurrence: OccurrenceBasis
    detection: DetectionBasis
    severity_note: str


class FailureModeData(_M):
    """A failure mode seen on the line: incidents grouped by machine and fault code, plus the approved 8D."""
    machine_name: str = Field(default="", max_length=300)
    process_step: str = Field(default="", max_length=300)
    fault_code: Optional[str] = Field(default=None, max_length=100)
    title: str = Field(max_length=MAX_TEXT)
    failures: int = Field(ge=0)
    window_days: float = Field(gt=0)
    worst_incident_severity: Optional[int] = Field(default=None, ge=1, le=4)
    root_cause: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    root_cause_category: Optional[str] = None
    permanent_fixes: list[str] = Field(default_factory=list)
    detection_controls: list[Control] = Field(default_factory=list)
    incident_ids: list[str] = Field(default_factory=list)
    report_ids: list[str] = Field(default_factory=list)


class ProposedRow(_M):
    row: PfmeaRow
    score: RowScore
    basis: RowBasis
    fault_code: Optional[str]
    incident_ids: list[str]
    report_ids: list[str]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


def _check(v: int, name: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 10:
        raise PfmeaInputError(f"{name} must be a whole number from 1 to 10", field=name)
    return v


def rpn(s: int, o: int, d: int) -> int:
    return _check(s, "severity") * _check(o, "occurrence") * _check(d, "detection")


def _band_o(o: int) -> int:
    return 0 if o >= 8 else 1 if o >= 6 else 2 if o >= 4 else 3 if o >= 2 else 4


def _band_d(d: int) -> int:
    return 0 if d >= 7 else 1 if d >= 5 else 2 if d >= 2 else 3


# AIAG-VDA (2019) action priority. Rows: occurrence 8-10, 6-7, 4-5, 2-3 (occurrence 1 is always Low);
# columns: detection 7-10, 5-6, 2-4, 1.
_AP_TABLE: dict[str, tuple[str, ...]] = {
    "9-10": ("HHHH", "HHHH", "HHHM", "HMLL"),
    "7-8": ("HHHH", "HHHM", "HMMM", "MMLL"),
    "4-6": ("HHMM", "MMML", "MLLL", "LLLL"),
    "2-3": ("MMLL", "LLLL", "LLLL", "LLLL"),
}


def action_priority(s: int, o: int, d: int) -> AP:
    """High / Medium / Low per the AIAG-VDA FMEA Handbook (2019) action priority table."""
    s, o, d = _check(s, "severity"), _check(o, "occurrence"), _check(d, "detection")
    if s == 1 or o == 1:
        return "L"
    band = "9-10" if s >= 9 else "7-8" if s >= 7 else "4-6" if s >= 4 else "2-3"
    return _AP_TABLE[band][_band_o(o)][_band_d(d)]  # type: ignore[return-value]


def score_row(row: PfmeaRow) -> RowScore:
    if row.severity is None or row.occurrence is None or row.detection is None:
        return RowScore(rpn=None, action_priority=None, complete=False)
    return RowScore(rpn=rpn(row.severity, row.occurrence, row.detection),
                    action_priority=action_priority(row.severity, row.occurrence, row.detection), complete=True)


def occurrence_from_data(failures: int, window_days: float) -> OccurrenceBasis:
    """Occurrence from the observed failure rate. Needs MIN_WINDOW_DAYS_FOR_OCCURRENCE days and a failure."""
    if failures < 0 or window_days <= 0:
        raise PfmeaInputError("failures must be >= 0 and the window positive", field="occurrence")
    if window_days < MIN_WINDOW_DAYS_FOR_OCCURRENCE:
        return OccurrenceBasis(rating=None, status="not_enough_data", failures=failures, window_days=window_days,
                               failures_per_year=None,
                               message=f"Not enough data: {window_days:.0f} days of history; occurrence from data "
                                       f"needs at least {MIN_WINDOW_DAYS_FOR_OCCURRENCE}. The engineer sets it.")
    if failures == 0:
        return OccurrenceBasis(rating=None, status="not_enough_data", failures=0, window_days=window_days,
                               failures_per_year=0.0,
                               message="No failures recorded: the data cannot say how rare it is. The engineer "
                                       "sets occurrence from the prevention controls.")
    rate = failures * 365 / window_days
    rating = next(r for lo, r in OCCURRENCE_SCALE if rate >= lo)
    return OccurrenceBasis(rating=rating, status="ok", failures=failures, window_days=window_days,
                           failures_per_year=round(rate, 3),
                           message=f"{failures} failure{'' if failures == 1 else 's'} in {window_days:.0f} days = "
                                   f"{rate:.1f} per year -> O{rating}.")


def detection_from_controls(controls: Sequence[Control]) -> DetectionBasis:
    """Detection from the best (lowest) rated detection control; unknown with no detection control."""
    rated = [(DETECTION_BY_CONTROL[c.kind], c) for c in controls if c.kind in DETECTION_BY_CONTROL]
    if not rated:
        return DetectionBasis(rating=None, status="not_enough_data", control=None,
                              message="No detection control recorded. The engineer sets detection.")
    d, c = min(rated, key=lambda x: x[0])
    return DetectionBasis(rating=d, status="ok", control=c.text,
                          message=f"Best detection control: {c.text} ({c.kind.replace('_', ' ')}) -> D{d}.")


def severity_from_incident(incident_severity: int) -> int:
    if incident_severity not in SEVERITY_FROM_INCIDENT:
        raise PfmeaInputError("incident severity must be 1 (line down) to 4 (minor)", field="severity")
    return SEVERITY_FROM_INCIDENT[incident_severity]


def check_row(row: PfmeaRow) -> PfmeaCheckResult:
    """Whether a row may be approved: core fields set, a High row has an action or a justification, every
    open action has an owner and a due date."""
    issues: list[PfmeaIssue] = []
    for f in ("process_step", "failure_mode", "effect", "cause"):
        if not getattr(row, f).strip():
            issues.append(PfmeaIssue(code="missing_field", field=f, message=f"{f.replace('_', ' ').capitalize()} is empty"))
    for f in ("severity", "occurrence", "detection"):
        if getattr(row, f) is None:
            issues.append(PfmeaIssue(code="missing_field", field=f, message=f"Set the {f} rating (1-10)"))
    sc = score_row(row)
    if sc.action_priority == "H" and not row.actions and not row.justification.strip():
        issues.append(PfmeaIssue(code="high_priority_without_action", field="actions",
                            message="Action priority High: add an action or record why none is needed"))
    for i, a in enumerate(row.actions):
        if a.status != "open":
            continue
        if not a.owner.strip():
            issues.append(PfmeaIssue(code="action_without_owner", field=f"actions[{i}]", message=f"'{a.text}' has no owner"))
        if not a.due_on:
            issues.append(PfmeaIssue(code="action_without_due", field=f"actions[{i}]", message=f"'{a.text}' has no due date"))
    return PfmeaCheckResult(ok=not issues, issues=issues)


def propose_rows(modes: Sequence[FailureModeData]) -> list[ProposedRow]:
    """PFMEA rows from failure modes seen on the line. Failure mode = the incident title, cause = the approved
    8D root cause, prevention = its permanent fixes, occurrence from the failure rate, detection from controls."""
    out: list[ProposedRow] = []
    for m in modes:
        occ = occurrence_from_data(m.failures, m.window_days)
        det = detection_from_controls(m.detection_controls)
        sev = severity_from_incident(m.worst_incident_severity) if m.worst_incident_severity else None
        note = (f"Proposed S{sev} from the worst incident severity ({m.worst_incident_severity}); confirm it. "
                "Safety or regulatory effects are 9-10 and only a person sets them." if sev else
                "No incident severity: the engineer sets severity.")
        row = PfmeaRow(
            process_step=m.process_step or m.machine_name, function="",
            failure_mode=m.title + (f" ({m.fault_code})" if m.fault_code and m.fault_code not in m.title else ""),
            effect="", severity=sev, cause=m.root_cause or "",
            prevention_controls=[Control(kind="pm_task" if "pm" in f.lower() else "other", text=f[:MAX_TEXT])
                                 for f in m.permanent_fixes[:MAX_ITEMS] if f.strip()],
            occurrence=occ.rating, detection_controls=list(m.detection_controls[:MAX_ITEMS]), detection=det.rating)
        out.append(ProposedRow(row=row, score=score_row(row),
                               basis=RowBasis(occurrence=occ, detection=det, severity_note=note),
                               fault_code=m.fault_code, incident_ids=list(m.incident_ids),
                               report_ids=list(m.report_ids)))
    return out


def xlsx_rows(rows: Sequence[PfmeaRow]) -> list[list[object]]:
    """Header plus one list per row in the standard PFMEA sheet layout (COLUMNS)."""
    out: list[list[object]] = [list(COLUMNS)]
    for r in rows:
        sc = score_row(r)
        open_ = [a for a in r.actions if a.status != "cancelled"]
        out.append([
            r.process_step, r.function, r.failure_mode, r.effect, r.severity, r.cause,
            "; ".join(c.text for c in r.prevention_controls), r.occurrence,
            "; ".join(c.text for c in r.detection_controls), r.detection, sc.rpn, sc.action_priority,
            "; ".join(a.text for a in open_), "; ".join(a.owner for a in open_ if a.owner),
            "; ".join(a.due_on for a in open_ if a.due_on), r.justification,
        ])
    return out


__all__ = [
    "AP", "COLUMNS", "DETECTION_BY_CONTROL", "MIN_WINDOW_DAYS_FOR_OCCURRENCE", "OCCURRENCE_SCALE", "POLICY_VERSION",
    "SEVERITY_FROM_INCIDENT", "SOURCE", "PfmeaCheckResult", "Control", "DetectionBasis", "FailureModeData", "PfmeaIssue",
    "OccurrenceBasis", "PfmeaInputError", "PfmeaRow", "ProposedRow", "RowAction", "RowBasis", "RowScore",
    "action_priority", "check_row", "detection_from_controls", "occurrence_from_data", "propose_rows", "rpn",
    "score_row", "severity_from_incident", "xlsx_rows",
]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
CheckResult = PfmeaCheckResult
Issue = PfmeaIssue
