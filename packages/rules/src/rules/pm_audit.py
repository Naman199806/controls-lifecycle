"""PM audit (brief 156): four fixed rules run on every machine of a line, each flag with the records behind it.

Rules (``rule_id``):
  PMA-1  PM completion below MIN_COMPLETION in the last COMPLETION_WINDOW_DAYS. Due = window // interval for each
         active task with an interval in days no longer than the window; done = its completed preventive work
         orders in the window, at most the number due (an extra run does not hide a missed one). A machine with no
         preventive work orders at all (no CMMS history) has no completion figure rather than 0 %.
  PMA-2  "Failure despite PM": a corrective stop (incident or corrective work order) within FAILURE_AFTER_PM_DAYS
         after a completed PM on the same machine, for a fault code the PM task lists. A task with no fault
         codes covers nothing, so it is never flagged here.
  PMA-3  "PM that never finds anything": the last NO_FINDING_STREAK or more completions of a task in a row had no
         finding (no failure code) and used no part. Suggests stretching the interval by STRETCH_FACTOR, never past
         the interval a manual states.
  PMA-4  The task's interval is longer than the OEM interval, only when a manual page states one (the page and line
         are cited). Otherwise the task says "OEM interval not found" and nothing is flagged.

A work order counts for a task when the caller links it (``task_id``), when its description is the task title, or
when the task came from the CMMS sync with the description's key (``cmms_external_id``). Nothing here calls a
model, reads the clock or touches I/O. AI may only summarise the table, citing flag ids; a person decides.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

from .reliability import FailureRecord

POLICY_VERSION = "pm-audit-1.0"
SOURCE = ("PM compliance (completed / scheduled PMs, 80 % floor at 90 days): SMRP Best Practice metric 5.4.15 "
          "(PM schedule compliance). Failures soon after a PM and PMs that find nothing as signs of an ineffective "
          "task or interval: F. S. Nowlan and H. F. Heap, Reliability-Centered Maintenance (1978); SAE JA1011 / "
          "JA1012. OEM intervals only as stated on a cited manual page.")
COMPLETION_WINDOW_DAYS = 90
MIN_COMPLETION = 0.8
FAILURE_AFTER_PM_DAYS = 7
NO_FINDING_STREAK = 6
STRETCH_FACTOR = 1.5
OEM_TOLERANCE = 0.05          # a month is 30 days; 5 % absorbs calendar rounding before calling a PM "longer"
MAX_PAGES = 2000
MAX_EVIDENCE = 30

Kind = Literal["failure_despite_pm", "longer_than_oem", "low_completion", "never_finds"]
PRIORITY: tuple[Kind, ...] = ("failure_despite_pm", "longer_than_oem", "low_completion", "never_finds")
RULE_OF: dict[str, str] = {"low_completion": "PMA-1", "failure_despite_pm": "PMA-2", "never_finds": "PMA-3",
                           "longer_than_oem": "PMA-4"}
RULES: dict[str, str] = {
    "PMA-1": f"PM completion below {int(MIN_COMPLETION * 100)}% in the last {COMPLETION_WINDOW_DAYS} days",
    "PMA-2": f"Corrective stop within {FAILURE_AFTER_PM_DAYS} days after a completed PM, for a fault the PM covers",
    "PMA-3": f"PM completed {NO_FINDING_STREAK} or more times in a row with no finding and no part used",
    "PMA-4": "PM interval longer than the interval a manual page states",
}
OEM_NOT_FOUND = "OEM interval not found"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PmAuditTask(_M):
    """An active PM task of a machine."""
    id: str
    title: str = Field(min_length=1, max_length=300)
    kind: str = "other"
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)
    interval_hours: Optional[int] = Field(default=None, ge=1, le=200000)
    fault_codes: list[str] = Field(default_factory=list)
    external_id: Optional[str] = None


class PmAuditDone(_M):
    """A completed preventive work order (synced read-only from the CMMS)."""
    ref: str = Field(max_length=100)
    at: datetime
    description: Optional[str] = Field(default=None, max_length=2000)
    failure_code: Optional[str] = Field(default=None, max_length=100)
    part_ref: Optional[str] = Field(default=None, max_length=300)
    task_id: Optional[str] = None
    label: str = Field(default="", max_length=300)


class PmAuditManualPage(_M):
    document_id: str
    page: int = Field(ge=1)
    text: str
    filename: Optional[str] = None


class PmAuditOemInterval(_M):
    document_id: str
    page: int
    line: int
    quote: str
    days: Optional[float] = None
    hours: Optional[float] = None


class PmAuditOemCheck(_M):
    task_id: str
    task_title: str
    status: Literal["longer_than_oem", "within_oem", "different_unit", "not_found", "no_interval"]
    oem: Optional[PmAuditOemInterval] = None
    message: str


class PmAuditEvidence(_M):
    kind: Literal["pm_done", "stop", "task", "manual_page"]
    ref: str = ""
    source: Optional[str] = Field(default=None, description="For a stop: incident | work_order")
    label: str = Field(default="", max_length=300)
    at: Optional[datetime] = None
    document_id: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None


class PmAuditFlag(_M):
    id: str = ""
    rule_id: str
    kind: Kind
    rule: str
    machine_id: str
    machine_name: str
    task_id: Optional[str] = None
    task_title: Optional[str] = None
    title: str
    why: str
    suggested_change: str
    proposed_interval_days: Optional[int] = None
    evidence: list[PmAuditEvidence]


class PmAuditTaskCompletion(_M):
    task_id: str
    title: str
    interval_days: int
    due: int
    done: int


class PmAuditMachineInput(_M):
    machine_id: str
    machine_name: str
    tasks: list[PmAuditTask] = Field(default_factory=list)
    done: list[PmAuditDone] = Field(default_factory=list)
    stops: list[FailureRecord] = Field(default_factory=list)
    manual_pages: list[PmAuditManualPage] = Field(default_factory=list)


class PmAuditMachine(_M):
    machine_id: str
    machine_name: str
    status: Literal["flagged", "ok", "no_pm"]
    completion_pct: Optional[float]
    completion: list[PmAuditTaskCompletion]
    flags: list[PmAuditFlag]
    oem_checks: list[PmAuditOemCheck]
    suggested_change: Optional[str]
    unmatched_pm_work_orders: int


class PmAuditLine(_M):
    as_of: datetime
    completion_window_start: datetime
    machines: list[PmAuditMachine]
    counts: dict[str, int]
    rules: dict[str, str] = Field(default_factory=lambda: dict(RULES))
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


class PmAuditSuggestion(_M):
    """One card for the suggestions inbox (brief 154): the adapter's output, decided here, phrased by no model."""
    kind: Literal["pm_audit"] = "pm_audit"
    line_id: str
    machine_id: str
    rule_id: str
    title: str
    why: str
    action: str
    cites: list[str]
    href: str
    dedupe_key: str


# ---- matching -----------------------------------------------------------------------------------

def description_key(text: Optional[str]) -> str:
    """The key the CMMS sync groups preventive work orders by (routes/pm.py tasks_from_cmms)."""
    return " ".join((text or "").split()).casefold()[:200]


def cmms_external_id(key: str) -> str:
    return "desc:" + hashlib.sha1(key.encode()).hexdigest()[:16]


def task_matches(task: PmAuditTask, d: PmAuditDone) -> bool:
    if d.task_id is not None:
        return d.task_id == task.id
    key = description_key(d.description)
    if not key:
        return False
    return key == description_key(task.title) or (task.external_id is not None
                                                   and task.external_id == cmms_external_id(key))


def _code(c: Optional[str]) -> str:
    return "".join((c or "").split()).casefold()


def _found(d: PmAuditDone) -> bool:
    return bool((d.failure_code or "").strip() or (d.part_ref or "").strip())


# ---- OEM intervals ------------------------------------------------------------------------------

_UNIT_DAYS = {"day": 1.0, "week": 7.0, "month": 30.0, "year": 365.0}
_UNIT = (r"(?P<unit>operating\s+hours?|hours?|hrs?|h|days?|d|weeks?|wks?|months?|mos?|years?|yrs?)")
_EVERY = re.compile(r"\bevery\s+(?:(?P<n>\d+(?:[.,]\d+)?)\s*)?" + _UNIT + r"\b", re.I)
_DASHED = re.compile(r"\b(?P<n>\d+(?:[.,]\d+)?)[- ](?P<unit>hour|hr|day|week|month|year)s?\b(?=[- ]?(?:service|"
                     r"interval|inspection|check|maintenance|:))", re.I)
_ADVERB = re.compile(r"\b(?P<w>daily|weekly|monthly|quarterly|annually|yearly)\b", re.I)
_ADVERB_DAYS = {"daily": 1.0, "weekly": 7.0, "monthly": 30.0, "quarterly": 90.0, "annually": 365.0, "yearly": 365.0}


def _unit(u: str) -> str:
    u = u.casefold()
    if "operating" in u or u.startswith("h"):
        return "hour"
    if u.startswith("d"):
        return "day"
    if u.startswith("w"):
        return "week"
    if u.startswith("m"):
        return "month"
    return "year"


def _interval_in(line: str) -> Optional[tuple[Optional[float], Optional[float]]]:
    """(days, hours) of the first interval stated on a line, or None."""
    for rx in (_EVERY, _DASHED):
        m = rx.search(line)
        if m:
            n = float((m.group("n") or "1").replace(",", "."))
            if n <= 0:
                continue
            u = _unit(m.group("unit"))
            return (None, n) if u == "hour" else (n * _UNIT_DAYS[u], None)
    m = _ADVERB.search(line)
    if m:
        return _ADVERB_DAYS[m.group("w").casefold()], None
    return None


def extract_oem_intervals(pages: Sequence[PmAuditManualPage]) -> list[PmAuditOemInterval]:
    """Every manual line that states a maintenance interval, with its page and line. Pure text rules."""
    out: list[PmAuditOemInterval] = []
    for p in list(pages)[:MAX_PAGES]:
        for n, raw in enumerate(p.text.splitlines(), start=1):
            line = " ".join(raw.split())
            if not line:
                continue
            got = _interval_in(line)
            if got:
                out.append(PmAuditOemInterval(document_id=p.document_id, page=p.page, line=n, quote=line[:300],
                                       days=got[0], hours=got[1]))
    return out


_GENERIC = frozenset({
    "inspect", "inspection", "check", "clean", "cleaning", "replace", "replacement", "lubricate", "lubrication",
    "grease", "adjust", "adjustment", "service", "maintenance", "every", "with", "from", "the", "and", "for", "all",
    "condition", "verify", "test", "change", "visual", "monthly", "weekly", "daily", "yearly", "annually",
    "quarterly", "hours", "hour", "days", "weeks", "months", "years", "operating", "interval", "intervals",
})
_WORD = re.compile(r"[a-zäöüß]+", re.I)


def _tokens(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text.casefold()):
        if len(w) < 3 or w in _GENERIC:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def oem_interval_for(task: PmAuditTask, intervals: Sequence[PmAuditOemInterval]) -> Optional[PmAuditOemInterval]:
    """The manual line about this task: most shared words (generic verbs ignored); ties go to the shorter interval."""
    want = _tokens(task.title)
    best: Optional[tuple[int, float, PmAuditOemInterval]] = None
    for iv in intervals:
        score = len(want & _tokens(iv.quote))
        if score == 0:
            continue
        size = iv.days if iv.days is not None else (iv.hours or 0) / 24
        if best is None or score > best[0] or (score == best[0] and size < best[1]):
            best = (score, size, iv)
    return best[2] if best else None


def _cite(iv: PmAuditOemInterval) -> str:
    return f"p. {iv.page}"


def oem_check(task: PmAuditTask, intervals: Sequence[PmAuditOemInterval]) -> PmAuditOemCheck:
    iv = oem_interval_for(task, intervals)
    base = dict(task_id=task.id, task_title=task.title)
    if iv is None:
        return PmAuditOemCheck(**base, status="not_found", message=OEM_NOT_FOUND)
    if task.interval_days is None and task.interval_hours is None:
        return PmAuditOemCheck(**base, status="no_interval", oem=iv, message="The task has no interval to compare.")
    for mine, theirs, unit in ((task.interval_days, iv.days, "days"), (task.interval_hours, iv.hours, "hours")):
        if mine is not None and theirs is not None:
            if mine > theirs * (1 + OEM_TOLERANCE):
                return PmAuditOemCheck(**base, status="longer_than_oem", oem=iv,
                                message=f"Every {mine} {unit}; the manual says every {theirs:g} {unit} ({_cite(iv)}).")
            return PmAuditOemCheck(**base, status="within_oem", oem=iv,
                            message=f"Every {mine} {unit}; the manual says every {theirs:g} {unit} ({_cite(iv)}).")
    return PmAuditOemCheck(**base, status="different_unit", oem=iv,
                    message=f"The manual gives the interval in {'hours' if iv.hours else 'days'} ({_cite(iv)}); "
                            "the task uses the other unit, so they are not compared.")


# ---- the rules ----------------------------------------------------------------------------------

def _ev_done(d: PmAuditDone, note: str = "") -> PmAuditEvidence:
    label = d.label or f"PM {d.ref}{': ' + d.description if d.description else ''}"
    return PmAuditEvidence(kind="pm_done", ref=d.ref, at=d.at, label=(label + note)[:300])


def _ev_stop(f: FailureRecord) -> PmAuditEvidence:
    return PmAuditEvidence(kind="stop", ref=f.ref, at=f.at, source=f.source,
                         label=f"{f.fault_code or 'no code'} · {f.label or f.source}"[:300])


def _ev_task(t: PmAuditTask) -> PmAuditEvidence:
    every = f"every {t.interval_days} days" if t.interval_days else (
        f"every {t.interval_hours} h" if t.interval_hours else "no interval")
    return PmAuditEvidence(kind="task", ref=t.id, label=f"{t.title} · {every}"[:300])


def _ev_page(iv: PmAuditOemInterval) -> PmAuditEvidence:
    return PmAuditEvidence(kind="manual_page", ref=f"{iv.document_id}#p{iv.page}", document_id=iv.document_id,
                         page=iv.page, quote=iv.quote, label=f"Manual {_cite(iv)}, line {iv.line}")


def _flag(m: PmAuditMachineInput, kind: Kind, t: Optional[PmAuditTask], title: str, why: str, change: str,
          evidence: list[PmAuditEvidence], proposed: Optional[int] = None) -> PmAuditFlag:
    rid = RULE_OF[kind]
    return PmAuditFlag(rule_id=rid, kind=kind, rule=RULES[rid], machine_id=m.machine_id, machine_name=m.machine_name,
                     task_id=t.id if t else None, task_title=t.title if t else None, title=title, why=why,
                     suggested_change=change, proposed_interval_days=proposed, evidence=evidence[:MAX_EVIDENCE])


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _completion(m: PmAuditMachineInput, done_by: dict[str, list[PmAuditDone]], as_of: datetime
                ) -> tuple[list[PmAuditTaskCompletion], Optional[float], Optional[PmAuditFlag]]:
    start = as_of - timedelta(days=COMPLETION_WINDOW_DAYS)
    rows: list[PmAuditTaskCompletion] = []
    ev: list[PmAuditEvidence] = []
    for t in m.tasks:
        if t.interval_days is None or t.interval_days > COMPLETION_WINDOW_DAYS:
            continue
        due = COMPLETION_WINDOW_DAYS // t.interval_days
        got = [d for d in done_by[t.id] if start <= d.at <= as_of]
        rows.append(PmAuditTaskCompletion(task_id=t.id, title=t.title, interval_days=t.interval_days, due=due,
                                   done=len(got)))
        ev.append(PmAuditEvidence(kind="task", ref=t.id, label=f"{t.title}: {min(len(got), due)} of {due} done"[:300]))
        ev += [_ev_done(d) for d in got]
    if not rows or not m.done:      # no PM work orders synced at all: unknown, not 0 %
        return rows, None, None
    due = sum(r.due for r in rows)
    ok = sum(min(r.done, r.due) for r in rows)
    pct = ok / due
    if pct >= MIN_COMPLETION:
        return rows, pct, None
    flag = _flag(m, "low_completion", None, f"PM completion {_pct(pct)} in {COMPLETION_WINDOW_DAYS} days",
                 f"{ok} of {due} PMs due in the last {COMPLETION_WINDOW_DAYS} days were completed ({_pct(pct)}, "
                 f"below {_pct(MIN_COMPLETION)}).",
                 f"Get the missed PMs done and find out why they slip: {due - ok} of {due} were not completed.", ev)
    return rows, pct, flag


def _despite(m: PmAuditMachineInput, t: PmAuditTask, dones: list[PmAuditDone]) -> Optional[PmAuditFlag]:
    codes = {_code(c) for c in t.fault_codes if _code(c)}
    if not codes:
        return None
    pairs: list[tuple[PmAuditDone, FailureRecord]] = []
    for f in m.stops:
        if _code(f.fault_code) not in codes:
            continue
        before = [d for d in dones if d.at < f.at <= d.at + timedelta(days=FAILURE_AFTER_PM_DAYS)]
        if before:
            pairs.append((max(before, key=lambda d: d.at), f))
    if not pairs:
        return None
    ev: list[PmAuditEvidence] = [_ev_task(t)]
    for d, f in pairs:
        ev += [_ev_done(d), _ev_stop(f)]
    d, f = pairs[-1]
    gap = (f.at - d.at).total_seconds() / 86400
    gap_txt = f"{round(gap)} days" if gap >= 1 else "less than a day"
    n = len(pairs)
    return _flag(m, "failure_despite_pm", t, f"Failure despite PM: {t.title}",
                 f"{n} stop{'s' if n > 1 else ''} for {f.fault_code} came within {FAILURE_AFTER_PM_DAYS} days of "
                 f"this PM being completed; the latest {gap_txt} after {d.ref}.",
                 f"Review what the PM checks for {f.fault_code} (its steps, or its interval): it ran but did not "
                 "prevent the stop.", ev)


def _never_finds(m: PmAuditMachineInput, t: PmAuditTask, dones: list[PmAuditDone], oem: PmAuditOemCheck) -> Optional[PmAuditFlag]:
    streak: list[PmAuditDone] = []
    for d in sorted(dones, key=lambda d: d.at, reverse=True):
        if _found(d):
            break
        streak.append(d)
    if len(streak) < NO_FINDING_STREAK:
        return None
    proposed: Optional[int] = None
    change = "Consider stretching the interval (set one first) or replacing it with a condition check."
    if t.interval_days:
        proposed = round(t.interval_days * STRETCH_FACTOR)
        cap = oem.oem if oem.oem is not None and oem.oem.days is not None and proposed > oem.oem.days else None
        if cap is not None:
            proposed = int(cap.days or 0)
        if proposed <= t.interval_days:
            proposed = None
            change = (f"Keep the interval: it is already at the manual's interval ({_cite(cap)}). "
                      "Consider a condition check instead." if cap else change)
        else:
            tail = f", the manual's interval ({_cite(cap)})" if cap else ""
            change = f"Stretch the interval from {t.interval_days} to {proposed} days{tail}, then watch for stops."
    ev = [_ev_task(t)] + [_ev_done(d, " · no finding, no part") for d in streak]
    return _flag(m, "never_finds", t, f"PM that never finds anything: {t.title}",
                 f"The last {len(streak)} completions in a row recorded no finding and used no part.", change, ev,
                 proposed)


def _longer(m: PmAuditMachineInput, t: PmAuditTask, oem: PmAuditOemCheck) -> Optional[PmAuditFlag]:
    if oem.status != "longer_than_oem" or oem.oem is None:
        return None
    iv = oem.oem
    if iv.days is not None and t.interval_days is not None:
        proposed: Optional[int] = int(iv.days)
        change = f"Shorten the interval from {t.interval_days} to {proposed} days, as the manual states ({_cite(iv)})."
    else:
        proposed = None
        change = f"Shorten the interval from {t.interval_hours} to {iv.hours:g} hours, as the manual states ({_cite(iv)})."
    return _flag(m, "longer_than_oem", t, f"Interval longer than the manual: {t.title}", oem.message, change,
                 [_ev_task(t), _ev_page(iv)], proposed)


def audit_machine(m: PmAuditMachineInput, *, as_of: datetime) -> PmAuditMachine:
    done = [d for d in m.done if d.at <= as_of]
    done_by = {t.id: sorted((d for d in done if task_matches(t, d)), key=lambda d: d.at) for t in m.tasks}
    matched = {id(d) for ds in done_by.values() for d in ds}
    intervals = extract_oem_intervals(m.manual_pages)
    checks = [oem_check(t, intervals) for t in m.tasks]
    rows, pct, low = _completion(m, done_by, as_of)
    flags: list[PmAuditFlag] = [low] if low else []
    for t, chk in zip(m.tasks, checks):
        for f in (_despite(m, t, done_by[t.id]), _never_finds(m, t, done_by[t.id], chk), _longer(m, t, chk)):
            if f:
                flags.append(f)
    flags.sort(key=lambda f: PRIORITY.index(f.kind))
    status = "no_pm" if not m.tasks else ("flagged" if flags else "ok")
    return PmAuditMachine(machine_id=m.machine_id, machine_name=m.machine_name, status=status, completion_pct=pct,
                        completion=rows, flags=flags, oem_checks=checks,
                        suggested_change=flags[0].suggested_change if flags else None,
                        unmatched_pm_work_orders=sum(1 for d in done if id(d) not in matched))


def audit_line(machines: Sequence[PmAuditMachineInput], *, as_of: datetime) -> PmAuditLine:
    """Every machine of a line; flagged machines first (most serious flag, then most flags), then by name. Flags are
    numbered F1.. in that order so a summary can cite them."""
    got = [audit_machine(m, as_of=as_of) for m in machines]
    order = {"flagged": 0, "ok": 1, "no_pm": 2}
    got.sort(key=lambda a: (order[a.status], min((PRIORITY.index(f.kind) for f in a.flags), default=len(PRIORITY)),
                            -len(a.flags), a.machine_name.casefold()))
    n = 0
    for a in got:
        for f in a.flags:
            n += 1
            f.id = f"F{n}"
    counts = {k: sum(1 for a in got for f in a.flags if f.kind == k) for k in PRIORITY}
    counts["machines"] = len(got)
    counts["machines_flagged"] = sum(1 for a in got if a.status == "flagged")
    counts["oem_not_found"] = sum(1 for a in got for c in a.oem_checks if c.status == "not_found")
    return PmAuditLine(as_of=as_of, completion_window_start=as_of - timedelta(days=COMPLETION_WINDOW_DAYS),
                     machines=got, counts=counts)


def to_suggestions(line: PmAuditLine, *, line_id: str) -> list[PmAuditSuggestion]:
    """Adapter for the suggestions inbox (brief 154): one card per flag, the same finding keyed the same way."""
    out: list[PmAuditSuggestion] = []
    for a in line.machines:
        for f in a.flags:
            out.append(PmAuditSuggestion(
                line_id=line_id, machine_id=a.machine_id, rule_id=f.rule_id, title=f"{a.machine_name}: {f.title}",
                why=f.why, action=f.suggested_change, cites=[e.ref for e in f.evidence if e.ref],
                href=f"/machines/{a.machine_id}/pm?view=audit",
                dedupe_key=f"pm_audit:{f.rule_id}:{a.machine_id}:{f.task_id or ''}"))
    return out


__all__ = [
    "COMPLETION_WINDOW_DAYS", "FAILURE_AFTER_PM_DAYS", "MIN_COMPLETION", "NO_FINDING_STREAK", "OEM_NOT_FOUND",
    "POLICY_VERSION", "RULES", "SOURCE", "STRETCH_FACTOR", "PmAuditEvidence", "PmAuditFlag", "PmAuditTask", "PmAuditLine",
    "PmAuditMachine", "PmAuditMachineInput", "PmAuditManualPage", "PmAuditOemCheck", "PmAuditOemInterval", "PmAuditSuggestion", "PmAuditDone",
    "PmAuditTaskCompletion", "audit_line", "audit_machine", "cmms_external_id", "description_key", "extract_oem_intervals",
    "oem_check", "oem_interval_for", "task_matches", "to_suggestions",
]
