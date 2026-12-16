"""Operator round rules (brief 218): what a checkpoint is, which answers are abnormal, and when a round is done, late or
skipped. Fixed rules, no AI, no database. Source: the limits are the ones in the approved line-book section (change
control per ISO 9001:2015 8.5.6); the grace times below are Racklore's round compliance rule."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SECTION_TYPE = "rounds"
KINDS = ("ok", "reading", "photo", "choice")
FREQUENCIES = ("shift", "daily", "weekly")
#: How long after its period ends a round still counts (as late). After that it is skipped.
GRACE = {"shift": timedelta(hours=2), "daily": timedelta(hours=4), "weekly": timedelta(hours=24)}
MAX_NOTE = 500


class RoundAnswerError(ValueError):
    def __init__(self, message: str, checkpoint_id: str = "") -> None:
        super().__init__(message)
        self.checkpoint_id = checkpoint_id


@dataclass(frozen=True)
class Checkpoint:
    id: str
    label: str
    kind: str
    machine: str = ""
    area: str = ""
    unit: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    choices: tuple[str, ...] = ()
    normal: tuple[str, ...] = ()
    good_photo: str = ""


@dataclass(frozen=True)
class Judged:
    abnormal: bool
    answer: str          # what was answered, in words: "Not OK", "7.4 bar", "Low"


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime
    late_until: datetime


def _number(v: Any) -> Optional[float]:
    try:
        n = float(str(v).strip().replace(",", "."))
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _list(v: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in v.split(",") if x.strip())


def checkpoints(content: Mapping[str, Any]) -> list[Checkpoint]:
    """The ordered checkpoints of a `rounds` table section. A row with no "check" text is left out."""
    out: list[Checkpoint] = []
    for row in content.get("rows") or []:
        c = {k: str(v or "").strip() for k, v in (row.get("cells") or {}).items()}
        label = c.get("check", "")
        if not label:
            continue
        kind = c.get("type", "").lower()
        choices = _list(c.get("choices", ""))
        if kind not in KINDS or (kind == "choice" and not choices):
            kind = "ok"
        normal = tuple(x for x in _list(c.get("normal", "")) if x in choices) or choices[:1]
        out.append(Checkpoint(id=str(row.get("id")), label=label, kind=kind, machine=c.get("machine", ""), area=c.get("area", ""),
                              unit=c.get("unit", ""), min=_number(c.get("min", "")), max=_number(c.get("max", "")),
                              choices=choices, normal=normal, good_photo=c.get("good_photo", "")))
    return out


def judge(cp: Checkpoint, answer: Mapping[str, Any]) -> Judged:
    """Is this answer abnormal? Raises when there is no usable answer."""
    if cp.kind == "reading":
        v = _number(answer.get("value"))
        if v is None:
            raise RoundAnswerError(f"{cp.label}: enter the reading.", cp.id)
        bad = (cp.min is not None and v < cp.min) or (cp.max is not None and v > cp.max)
        return Judged(bad, f"{v:g} {cp.unit}".strip())
    if cp.kind == "choice":
        v = str(answer.get("choice") or "")
        if v not in cp.choices:
            raise RoundAnswerError(f"{cp.label}: pick one of {', '.join(cp.choices)}.", cp.id)
        return Judged(v not in cp.normal, v)
    r = answer.get("result")
    if r not in ("ok", "not_ok"):
        raise RoundAnswerError(f"{cp.label}: answer OK or Not OK.", cp.id)
    return Judged(r == "not_ok", "OK" if r == "ok" else "Not OK")


def check_answer(cp: Checkpoint, answer: Mapping[str, Any]) -> Judged:
    """``judge`` plus the evidence rules: a photo checkpoint needs its photo; an abnormal answer a note or a photo."""
    j = judge(cp, answer)
    photo, note = answer.get("photo_ref"), str(answer.get("note") or "").strip()
    if cp.kind == "photo" and not photo:
        raise RoundAnswerError(f"{cp.label}: take the photo.", cp.id)
    if j.abnormal and not (photo or note):
        raise RoundAnswerError(f"{cp.label}: add a note or a photo of what is wrong.", cp.id)
    return j


def check_round(cps: Sequence[Checkpoint], answers: Mapping[str, Mapping[str, Any]]) -> list[tuple[Checkpoint, Mapping[str, Any], Judged]]:
    out = []
    for cp in cps:
        a = answers.get(cp.id)
        if a is None:
            raise RoundAnswerError(f"{cp.label}: not answered.", cp.id)
        out.append((cp, a, check_answer(cp, a)))
    return out


def zone(name: str) -> Any:
    if name == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _local(day: date, hhmm: str, tz: Any) -> datetime:
    h, m = hhmm.split(":")
    return datetime.combine(day, time(int(h), int(m)), tzinfo=tz).astimezone(timezone.utc)


def periods(frequency: str, shifts: Sequence[Mapping[str, str]], tz_name: str, since: datetime, until: datetime) -> list[Period]:
    """Every period that overlaps [since, until), oldest first, in UTC. Shifts, days and weeks are the plant's local ones."""
    tz = zone(tz_name) or timezone.utc
    grace = GRACE[frequency]
    first = since.astimezone(tz).date() - timedelta(days=8)
    last = until.astimezone(tz).date() + timedelta(days=1)
    out: list[Period] = []
    d = first
    while d <= last:
        if frequency == "weekly":
            spans = [(_local(d, "00:00", tz), _local(d + timedelta(days=7), "00:00", tz))] if d.weekday() == 0 else []
        elif frequency == "daily":
            spans = [(_local(d, "00:00", tz), _local(d + timedelta(days=1), "00:00", tz))]
        else:
            spans = [(_local(d, s["start"], tz), _local(d + timedelta(days=0 if s["end"] > s["start"] else 1), s["end"], tz))
                     for s in shifts]
        out += [Period(a, b, b + grace) for a, b in spans if b > since and a < until]
        d += timedelta(days=1)
    return sorted(out, key=lambda p: p.start)


def status(p: Period, finished_at: Optional[datetime], now: datetime) -> str:
    """due | overdue (ended, still inside the grace) | done | late | skipped."""
    if finished_at is not None:
        return "done" if finished_at <= p.end else "late"
    if now < p.end:
        return "due"
    return "overdue" if now < p.late_until else "skipped"


def period_for(ps: Sequence[Period], named_start: Optional[datetime], finished_at: datetime) -> Optional[Period]:
    """The period a finished round counts for: the one the phone started it for when it was finished in time (late
    included), else the period it was finished in."""
    for p in ps:
        if p.start == named_start and p.start <= finished_at <= p.late_until:
            return p
    return next((p for p in ps if p.start <= finished_at < p.end), None)


def totals(statuses: Sequence[str]) -> dict[str, Any]:
    done, late, skipped = (statuses.count(x) for x in ("done", "late", "skipped"))
    closed = done + late + skipped
    return {"done": done, "late": late, "skipped": skipped, "open": len(statuses) - closed,
            "on_time_pct": round(100 * done / closed) if closed else None}
