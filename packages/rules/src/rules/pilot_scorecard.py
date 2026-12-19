"""Pilot scorecard and sign-off (brief 278): the before-and-after a plant manager can sign.

Fixed rules, no LLM, no randomness, no I/O. It reuses ``rules.impact`` for what a stop is and how its minutes count,
so this page, the Results page and the case study never disagree (docs/impact-method.md).

* **Baseline locked before go-live.** The baseline window must end the day before go-live or earlier, be at least
  ``MIN_BASELINE_DAYS`` long, and have been locked (a timestamp and a person) before go-live began. Otherwise there is
  no comparison and the scorecard says why. A baseline chosen after seeing pilot data is not a baseline.
* **Weekly minutes recovered per line.** Pilot week ``n`` is the 7 days from ``go_live + 7(n-1)``. Only COMPLETE weeks
  (last day on or before ``as_of``) are scored. Recovered minutes = baseline weekly minutes - that week's stop
  minutes, where baseline weekly minutes = baseline stop minutes / baseline days x 7. A stop belongs to the week its
  start falls in; stops with no end are left out and counted (as in ``rules.impact``).
* **Confounders are flagged, never hidden.** A week is flagged when production volume per day moved more than
  ``rules.impact.MAX_LOAD_CHANGE_PCT`` from the baseline's, or when the line was down for reasons that are not stops
  (planned shutdown, no orders, a rebuild). The HEADLINE counts only weeks with no flag; flagged weeks are listed
  beside it with the reason.
* **Confidence in plain words.** One of ``none``, ``low``, ``moderate``, ``good``, from stop counts and clean weeks
  only (see ``confidence``). It is a statement about how much the numbers can be leaned on, not a probability.
* **Sign-off.** For each line the plant manager approves or disputes the numbers they saw. Approval is tied to a
  digest of those numbers; if the numbers moved since, the approval is refused. An approved line is a locked snapshot
  with a hash-chained audit trail; nothing edits it afterwards. A dispute needs a comment.

It decides what may be said about measured results. It never says a part is compatible or safe to install.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Mapping, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from . import impact as _impact
from .impact import ImpactStop, ImpactWindow

RULE_VERSION = "pilot-scorecard-1"
MIN_BASELINE_DAYS = 28
MIN_STOPS = _impact.MIN_STOPS
MIN_CLEAN_WEEKS = 2
GOOD_CLEAN_WEEKS = 6
VOLUME_LIMIT_PCT = _impact.MAX_LOAD_CHANGE_PCT
SCORECARD_SOURCE = (
    f"Racklore pilot scorecard rule {RULE_VERSION}: baseline of at least {MIN_BASELINE_DAYS} days locked before "
    f"go-live; weekly minutes recovered = baseline weekly stop minutes - the week's stop minutes ({_impact.METHOD_DOC}); "
    f"weeks where volume moved more than {VOLUME_LIMIT_PCT:g}% or the line was down for other reasons are flagged and "
    f"left out of the headline; at least {MIN_STOPS} baseline stops and {MIN_CLEAN_WEEKS} clean weeks to compare.")

Confidence = Literal["none", "low", "moderate", "good"]
Status = Literal["ok", "baseline_not_locked", "baseline_too_short", "too_few_baseline_stops", "no_complete_week",
                 "too_few_clean_weeks"]


class PilotScorecardError(ValueError):
    pass


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


# ---- inputs -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class BaselineLock:
    start: date
    end: date
    locked_at: datetime
    locked_by: str


@dataclass(frozen=True)
class OtherDownDay:
    """A day the line was not producing for a reason that is not a stop (planned shutdown, no orders)."""
    day: date
    reason: str


@dataclass(frozen=True)
class LineInput:
    line_id: str
    name: str
    stops: Sequence[ImpactStop] = ()
    baseline_volume: Optional[float] = None            # units produced over the whole baseline window
    volume_by_day: Mapping[date, float] = field(default_factory=dict)
    other_down: Sequence[OtherDownDay] = ()


# ---- outputs ------------------------------------------------------------------------------------------

class WeekFlag(_Frozen):
    key: Literal["volume", "other_down", "missing_end"]
    message: str


class WeekRow(_Frozen):
    week: int
    start: date
    end: date
    stops: int
    minutes: float
    recovered_minutes: float
    flags: list[WeekFlag]
    clean: bool


class LineScorecard(_Frozen):
    line_id: str
    name: str
    status: Status
    message: str
    baseline_stops: int
    baseline_minutes: float
    baseline_weekly_minutes: Optional[float]
    weeks: list[WeekRow]
    clean_weeks: int
    flagged_weeks: int
    recovered_minutes: Optional[float]                 # clean weeks only
    recovered_minutes_all_weeks: Optional[float]
    confidence: Confidence
    confidence_words: str
    explanation: list[str]                             # the arithmetic, with this line's numbers (brief 262)
    digest: str
    rule_version: str = RULE_VERSION
    source: str = SCORECARD_SOURCE


class Scorecard(_Frozen):
    go_live: date
    as_of: date
    baseline_start: date
    baseline_end: date
    locked_at: datetime
    locked_by: str
    lines: list[LineScorecard]
    rule_version: str = RULE_VERSION
    source: str = SCORECARD_SOURCE


# ---- helpers ------------------------------------------------------------------------------------------

def _r1(x: float) -> float:
    return _impact.round_half(x, 1)


def _n(x: float) -> str:
    return _impact._n(x, 1)


def _day(t: datetime) -> date:
    return _impact._utc_day(t)


def _utc(t: datetime) -> datetime:
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def week_window(go_live: date, week: int) -> tuple[date, date]:
    start = go_live + timedelta(days=7 * (week - 1))
    return start, start + timedelta(days=6)


def complete_weeks(go_live: date, as_of: date) -> int:
    """Whole pilot weeks finished by ``as_of`` (the last day of a week counts once it is today or earlier)."""
    if as_of < go_live:
        return 0
    return ((as_of - go_live).days + 1) // 7


def check_lock(lock: BaselineLock, go_live: date) -> Optional[tuple[Status, str]]:
    if lock.end >= go_live:
        return "baseline_not_locked", "The baseline must end before go-live; this one reaches into the pilot."
    if _day(_utc(lock.locked_at)) >= go_live:
        return ("baseline_not_locked",
                f"The baseline was locked on {_day(_utc(lock.locked_at))}, not before go-live on {go_live}. "
                "Only a baseline fixed before the pilot starts counts.")
    days = (lock.end - lock.start).days + 1
    if days < MIN_BASELINE_DAYS:
        return "baseline_too_short", f"The baseline is {days} days; at least {MIN_BASELINE_DAYS} are needed."
    return None


def _flags(line: LineInput, w_start: date, w_end: date, base_daily_volume: Optional[float],
           missing_end: int) -> list[WeekFlag]:
    out: list[WeekFlag] = []
    vols = [v for d, v in line.volume_by_day.items() if w_start <= d <= w_end]
    if base_daily_volume and vols:
        week_daily = sum(vols) / 7
        change = (week_daily - base_daily_volume) / base_daily_volume * 100
        if abs(change) > VOLUME_LIMIT_PCT:
            out.append(WeekFlag(key="volume", message=(
                f"Production volume per day was {change:+.0f}% against the baseline (limit {VOLUME_LIMIT_PCT:g}%).")))
    down = sorted({o.day: o.reason for o in line.other_down if w_start <= o.day <= w_end}.items())
    if down:
        reasons = ", ".join(sorted({r for _, r in down}))
        out.append(WeekFlag(key="other_down", message=(
            f"Line down {len(down)} day{'s' if len(down) != 1 else ''} for other reasons ({reasons}).")))
    if missing_end:
        out.append(WeekFlag(key="missing_end", message=(
            f"{missing_end} stop{'s' if missing_end != 1 else ''} had no end time and "
            f"{'were' if missing_end != 1 else 'was'} left out.")))
    return out


def confidence(status: Status, baseline_stops: int, clean_weeks: int, clean_stops: int,
               flagged_weeks: int) -> tuple[Confidence, str]:
    """The fixed rule behind the plain-words statement. Never above 'good'; 'good' still says what to check."""
    if status != "ok":
        return "none", "Not enough to compare yet, so there is no number to lean on."
    total = clean_weeks + flagged_weeks
    if clean_weeks >= GOOD_CLEAN_WEEKS and clean_stops >= MIN_STOPS and baseline_stops >= 2 * MIN_STOPS \
            and flagged_weeks * 4 <= total:
        return "good", (f"Good: {clean_weeks} clean weeks and {baseline_stops} baseline stops. Still one plant and one "
                        "baseline, so confirm it matches what you saw on the floor.")
    if clean_weeks >= 4 and clean_stops >= MIN_STOPS and baseline_stops >= MIN_STOPS:
        return "moderate", (f"Moderate: {clean_weeks} clean weeks and {clean_stops} pilot stops in them. Weekly numbers "
                            "swing; look at the trend, not one week.")
    return "low", (f"Low: only {clean_weeks} clean week{'s' if clean_weeks != 1 else ''} and {clean_stops} pilot stop"
                   f"{'s' if clean_stops != 1 else ''} in them. Treat this as a first read, not a result.")


def _digest(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _empty(line: LineInput, status: Status, message: str, base_stops: int, base_min: float,
           base_weekly: Optional[float], weeks: list[WeekRow], lock: BaselineLock) -> LineScorecard:
    conf, words = confidence(status, base_stops, 0, 0, 0)
    digest = _digest({"v": RULE_VERSION, "line": line.line_id, "status": status, "lock": [lock.start, lock.end]})
    return LineScorecard(line_id=line.line_id, name=line.name, status=status, message=message, baseline_stops=base_stops,
                         baseline_minutes=base_min, baseline_weekly_minutes=base_weekly, weeks=weeks, clean_weeks=0,
                         flagged_weeks=0, recovered_minutes=None, recovered_minutes_all_weeks=None, confidence=conf,
                         confidence_words=words, explanation=[message], digest=digest)


def score_line(line: LineInput, lock: BaselineLock, go_live: date, as_of: date) -> LineScorecard:
    bad = check_lock(lock, go_live)
    win = ImpactWindow(lock.start, lock.end)
    in_base = [s for s in line.stops if win.holds(s.start)]
    base = [s for s in in_base if _impact._minutes(s) is not None]
    base_min = _r1(sum(_impact._minutes(s) or 0.0 for s in base))
    if bad:
        return _empty(line, bad[0], bad[1], len(base), base_min, None, [], lock)
    if len(base) < MIN_STOPS:
        return _empty(line, "too_few_baseline_stops",
                      f"Only {len(base)} baseline stops; at least {MIN_STOPS} are needed to compare.", len(base),
                      base_min, None, [], lock)
    base_days = (lock.end - lock.start).days + 1
    weekly = sum(_impact._minutes(s) or 0.0 for s in base) / base_days * 7
    base_daily_vol = line.baseline_volume / base_days if line.baseline_volume else None

    rows: list[WeekRow] = []
    for n in range(1, complete_weeks(go_live, as_of) + 1):
        ws, we = week_window(go_live, n)
        mine = [s for s in line.stops if ws <= _day(s.start) <= we]
        counted = [s for s in mine if _impact._minutes(s) is not None]
        minutes = sum(_impact._minutes(s) or 0.0 for s in counted)
        flags = _flags(line, ws, we, base_daily_vol, len(mine) - len(counted))
        rows.append(WeekRow(week=n, start=ws, end=we, stops=len(counted), minutes=_r1(minutes),
                            recovered_minutes=_r1(weekly - minutes), flags=flags, clean=not flags))
    clean = [r for r in rows if r.clean]
    flagged = len(rows) - len(clean)
    clean_stops = sum(r.stops for r in clean)
    status: Status = "ok"
    message = ""
    if not rows:
        status, message = "no_complete_week", "The first pilot week is not finished yet."
    elif len(clean) < MIN_CLEAN_WEEKS:
        status = "too_few_clean_weeks"
        message = (f"{len(clean)} clean week{'s' if len(clean) != 1 else ''} so far; at least {MIN_CLEAN_WEEKS} are "
                   "needed. Flagged weeks are listed, not counted.")
    recovered = _r1(sum(r.recovered_minutes for r in clean)) if status == "ok" else None
    all_weeks = _r1(sum(r.recovered_minutes for r in rows)) if rows else None
    conf, words = confidence(status, len(base), len(clean), clean_stops, flagged)
    if status == "ok":
        word = "recovered" if (recovered or 0) >= 0 else "lost (downtime went up)"
        message = f"{_n(abs(recovered or 0))} minutes {word} over {len(clean)} clean weeks."
    expl = [
        f"Baseline {lock.start} to {lock.end}: {len(base)} stops, {_n(base_min)} min over {base_days} days "
        f"= {_n(weekly)} min per week.",
        *(f"Week {r.week} ({r.start} to {r.end}): {_n(weekly)} - {_n(r.minutes)} = {_n(r.recovered_minutes)} min"
          + ("" if r.clean else " (flagged, not counted)") for r in rows),
    ]
    if status == "ok":
        expl.append(f"Headline: sum of clean weeks = {_n(recovered or 0)} min.")
    digest = _digest({"v": RULE_VERSION, "line": line.line_id, "lock": [lock.start, lock.end, lock.locked_at],
                      "weekly": _r1(weekly), "weeks": [[r.week, r.minutes, r.clean] for r in rows],
                      "recovered": recovered})
    return LineScorecard(line_id=line.line_id, name=line.name, status=status, message=message, baseline_stops=len(base),
                         baseline_minutes=base_min, baseline_weekly_minutes=_r1(weekly), weeks=rows,
                         clean_weeks=len(clean), flagged_weeks=flagged, recovered_minutes=recovered,
                         recovered_minutes_all_weeks=all_weeks, confidence=conf, confidence_words=words,
                         explanation=expl, digest=digest)


def build_scorecard(lines: Sequence[LineInput], lock: BaselineLock, go_live: date, as_of: date) -> Scorecard:
    return Scorecard(go_live=go_live, as_of=as_of, baseline_start=lock.start, baseline_end=lock.end,
                     locked_at=lock.locked_at, locked_by=lock.locked_by,
                     lines=[score_line(l, lock, go_live, as_of) for l in lines])


# ---- sign-off -----------------------------------------------------------------------------------------

Decision = Literal["approve", "dispute", "comment"]
LineState = Literal["pending", "approved", "disputed"]
GENESIS = "0" * 64


class SignOffError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class AuditEntry(_Frozen):
    seq: int
    line_id: str
    action: Decision
    by: str
    role: str
    at: datetime
    comment: str
    digest: str
    prev_hash: str
    hash: str


class Snapshot(_Frozen):
    """What an approval locked: the numbers the manager saw."""
    line_id: str
    name: str
    digest: str
    recovered_minutes: float
    clean_weeks: int
    flagged_weeks: int
    baseline_weekly_minutes: float
    first_week_start: date
    last_week_end: date
    confidence: Confidence
    confidence_words: str
    approved_by: str
    approved_role: str
    approved_at: datetime


class SignOff(_Frozen):
    states: dict[str, LineState] = {}
    snapshots: dict[str, Snapshot] = {}
    audit: list[AuditEntry] = []


def _entry_hash(prev: str, e: Mapping[str, Any]) -> str:
    return _digest({"prev": prev, **e})


def record(state: SignOff, card: LineScorecard, action: Decision, *, by: str, role: str, at: datetime,
           comment: str = "", seen_digest: Optional[str] = None) -> SignOff:
    """Apply one decision. Raises ``SignOffError`` with a stable code; returns a new state."""
    by, comment = by.strip(), comment.strip()
    if not by or not role.strip():
        raise SignOffError("SIGNOFF_WHO", "Say who you are and your role.")
    current = state.states.get(card.line_id, "pending")
    if current == "approved":
        raise SignOffError("SIGNOFF_LOCKED", "This line is approved and locked; its numbers cannot change.")
    if action == "comment" and not comment:
        raise SignOffError("SIGNOFF_COMMENT", "A comment cannot be empty.")
    if action == "dispute" and not comment:
        raise SignOffError("SIGNOFF_DISPUTE_NEEDS_COMMENT", "Say what is wrong with the numbers when you dispute them.")
    if action == "approve":
        if card.status != "ok" or card.recovered_minutes is None:
            raise SignOffError("SIGNOFF_NOT_READY", f"There is nothing to approve yet: {card.message}")
        if seen_digest != card.digest:
            raise SignOffError("SIGNOFF_STALE", "The numbers changed since you opened them. Review them again.")
    prev = state.audit[-1].hash if state.audit else GENESIS
    fields = {"seq": len(state.audit) + 1, "line_id": card.line_id, "action": action, "by": by, "role": role.strip(),
              "at": _utc(at).isoformat(), "comment": comment, "digest": card.digest}
    entry = AuditEntry(**{**fields, "at": _utc(at)}, prev_hash=prev, hash=_entry_hash(prev, fields))
    states = dict(state.states)
    snaps = dict(state.snapshots)
    if action == "approve":
        states[card.line_id] = "approved"
        snaps[card.line_id] = Snapshot(
            line_id=card.line_id, name=card.name, digest=card.digest, recovered_minutes=card.recovered_minutes or 0.0,
            clean_weeks=card.clean_weeks, flagged_weeks=card.flagged_weeks,
            baseline_weekly_minutes=card.baseline_weekly_minutes or 0.0, first_week_start=card.weeks[0].start,
            last_week_end=card.weeks[-1].end, confidence=card.confidence, confidence_words=card.confidence_words,
            approved_by=by, approved_role=role.strip(), approved_at=_utc(at))
    elif action == "dispute":
        states[card.line_id] = "disputed"
    else:
        states.setdefault(card.line_id, "pending")
    return SignOff(states=states, snapshots=snaps, audit=[*state.audit, entry])


def verify_audit(audit: Sequence[AuditEntry]) -> bool:
    """True when every entry's hash follows from the one before it: any edit to the trail breaks it."""
    prev = GENESIS
    for i, e in enumerate(audit, 1):
        fields = {"seq": i, "line_id": e.line_id, "action": e.action, "by": e.by, "role": e.role,
                  "at": _utc(e.at).isoformat(), "comment": e.comment, "digest": e.digest}
        if e.seq != i or e.prev_hash != prev or e.hash != _entry_hash(prev, fields):
            return False
        prev = e.hash
    return True


def approved_snapshots(state: SignOff) -> list[Snapshot]:
    """The only numbers a case study or LOI pack may use: approved lines, as locked."""
    return [state.snapshots[k] for k in sorted(state.snapshots) if state.states.get(k) == "approved"]


def pilot_summary(state: SignOff, lines: Sequence[LineScorecard]) -> dict[str, int]:
    st = [state.states.get(l.line_id, "pending") for l in lines]
    return {"approved": st.count("approved"), "disputed": st.count("disputed"), "pending": st.count("pending")}


__all__ = ["AuditEntry", "BaselineLock", "GENESIS", "LineInput", "LineScorecard", "MIN_BASELINE_DAYS", "MIN_CLEAN_WEEKS",
           "OtherDownDay", "PilotScorecardError", "RULE_VERSION", "SCORECARD_SOURCE", "Scorecard", "SignOff",
           "SignOffError", "Snapshot", "WeekFlag", "WeekRow", "approved_snapshots", "build_scorecard", "check_lock",
           "complete_weeks", "compute_from_json", "confidence", "golden_vectors", "pilot_summary", "record", "score_line", "verify_audit", "week_window"]


# ---- JSON form, shared with the web mirror (apps/web/features/pilot/logic.ts) ----------------------------

def _dt(s: str) -> datetime:
    return _utc(datetime.fromisoformat(s.replace("Z", "+00:00")))


def compute_from_json(case: Mapping[str, Any]) -> Scorecard:
    lock = BaselineLock(date.fromisoformat(case["baseline"][0]), date.fromisoformat(case["baseline"][1]),
                        _dt(case["locked_at"]), case.get("locked_by", "Synthetic"))
    lines = []
    for l in case["lines"]:
        stops = [ImpactStop(_dt(s["start"]), _dt(s["end"]) if s.get("end") else None, s.get("machine"),
                            s.get("fault_code"), s.get("ref", "")) for s in l.get("stops", [])]
        lines.append(LineInput(
            l["line_id"], l["name"], stops, l.get("baseline_volume"),
            {date.fromisoformat(k): v for k, v in l.get("volume_by_day", {}).items()},
            [OtherDownDay(date.fromisoformat(o[0]), o[1]) for o in l.get("other_down", [])]))
    return build_scorecard(lines, lock, date.fromisoformat(case["go_live"]), date.fromisoformat(case["as_of"]))


def _gen(first: str, n: int, minutes: float, every_hours: float = 48.0) -> list[dict[str, Any]]:
    t0 = datetime.fromisoformat(first + "T08:00:00+00:00")
    out = []
    for i in range(n):
        s = t0 + timedelta(hours=i * every_hours)
        out.append({"start": s.isoformat(), "end": (s + timedelta(minutes=minutes)).isoformat(), "machine": "M1",
                    "fault_code": f"F{i % 3}", "ref": f"s{i}"})
    return out


def _vector_cases() -> list[dict[str, Any]]:
    """Synthetic cases that pin the web mirror to this rule (``python -m rules.pilot_scorecard`` rewrites the file)."""
    pilot = [s for w in range(6) for s in _gen((date(2027, 2, 1) + timedelta(days=7 * w)).isoformat(), 3, 20)]
    base = _gen("2027-01-04", 14, 30)
    vol = {(date(2027, 2, 1) + timedelta(days=d)).isoformat(): (150.0 if 7 <= d < 14 else 100.0) for d in range(42)}
    common = {"baseline": ["2027-01-04", "2027-01-31"], "go_live": "2027-02-01", "as_of": "2027-03-14",
              "locked_at": "2027-01-31T08:00:00+00:00"}
    return [
        {**common, "lines": [{"line_id": "a", "name": "Line A", "stops": base + pilot}]},
        {**common, "lines": [{"line_id": "b", "name": "Line B", "stops": base + pilot, "baseline_volume": 2800,
                              "volume_by_day": vol, "other_down": [["2027-02-16", "planned shutdown"]]}]},
        {**common, "locked_at": "2027-02-03T08:00:00+00:00", "lines": [{"line_id": "c", "name": "Line C", "stops": base + pilot}]},
        {**common, "as_of": "2027-02-14", "lines": [{"line_id": "d", "name": "Line D", "stops": base + pilot}]},
        {**common, "lines": [{"line_id": "e", "name": "Line E", "stops": base[:4] + pilot}]},
    ]


def golden_vectors() -> list[dict[str, Any]]:
    return [{"inputs": c, "expected": compute_from_json(c).model_dump(mode="json")} for c in _vector_cases()]


if __name__ == "__main__":   # python -m rules.pilot_scorecard : rewrite the web mirror's vector file
    from pathlib import Path

    target = Path(__file__).resolve().parents[4] / "apps/web/features/pilot/scorecard-vectors.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(golden_vectors(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {target}")
