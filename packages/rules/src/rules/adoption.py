"""Adoption: are the techs actually using Racklore when a stop happens? (brief 148). Deterministic.

A pilot only proves something if the people at the line use Racklore when the line stops. These rules turn records
the plant already keeps (stops, and uses: troubleshooting opened, an answer confirmed or rejected, a fix logged) into
team-level signals and nudges. Rules, in plain words:

* Use. One record of a person (or a Slack / Teams channel) using Racklore on this line: `troubleshoot` (opened
  troubleshooting or asked a question), `answer_rated` (confirmed or rejected an answer) or `fix_logged`. Each use
  has a channel: app, phone, Slack / Teams (`chat`) or floor tablet (`floor`). A use that failed (`ok` false, for
  example a Slack question the bot could not answer because the channel is not mapped) is not use; it counts as a
  failure of its channel.
* Handled with Racklore. A stop is handled when at least one use on the same machine (or a line-level use with no
  machine) falls between `GRACE_BEFORE` before it started and `GRACE_AFTER` after it ended. A stop with no end yet
  counts uses up to `OPEN_STOP_LIMIT` after its start. `handled_with_racklore` is the one function for this; the
  weekly pilot check-in (brief 147) calls it too, so both pages give the same count.
* Minutes to first use. From the stop's start to the first use in that window; a use in the grace before the start
  counts as 0. The median is over handled stops only.
* Shift and day. A stop belongs to the shift running at its start (the line's shift calendar, in its time zone) and
  to that shift's production day; without a calendar, to the local day and no shift.
* Team level by default: per shift, per day, per channel and per role. A per-person view (`coach=True`) is only
  for the line owner and admins, is labelled as coaching, and lists people by name, never ranked.
* Nudges (each says what to try and cites the records it points to):
    - `shift_no_use`: the last `STREAK` or more stops of one shift, in a row, with no use.
    - `never_used`: a person on the line list for at least `NEVER_USED_AFTER` who has never used Racklore. The team
      view gives the count only; the coaching view names each person.
    - `channel_failing`: a channel with at least `FAIL_MIN` failures that are at least half of its attempts.

No LLM, no randomness, no network: inputs are sorted before use, so the same records always give the same result.
Adoption signals never say a part is compatible or safe to install.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from . import shift as shift_rules

RULES_VERSION = "adoption-1.0.0"
SOURCE = f"Adoption rules {RULES_VERSION} (brief 148, packages/rules/src/rules/adoption.py)"

GRACE_BEFORE = timedelta(minutes=10)      # a tech often opens troubleshooting before the stop is logged
GRACE_AFTER = timedelta(minutes=30)       # a fix is often logged just after the line runs again
OPEN_STOP_LIMIT = timedelta(hours=8)      # a stop with no end yet: uses up to this long after its start
STREAK = 3                                 # stops in a row on one shift with no use
NEVER_USED_AFTER = timedelta(days=7)      # on the line list this long and never used it
FAIL_MIN = 2                               # failures before a channel counts as failing
MAX_WINDOW = timedelta(days=92)

Channel = Literal["app", "phone", "chat", "floor"]
Kind = Literal["troubleshoot", "answer_rated", "fix_logged"]
CHANNELS: tuple[str, ...] = ("app", "phone", "chat", "floor")
CHANNEL_LABELS: Mapping[str, str] = {"app": "App", "phone": "Phone", "chat": "Slack / Teams", "floor": "Floor tablet"}
KINDS: tuple[str, ...] = ("troubleshoot", "answer_rated", "fix_logged")
KIND_LABELS: Mapping[str, str] = {"troubleshoot": "Opened troubleshooting", "answer_rated": "Confirmed or rejected an answer",
                                  "fix_logged": "Logged a fix"}
ROLES: tuple[str, ...] = ("owner", "engineer", "maintenance", "operator", "viewer", "contractor")
OTHER_ROLE = "other"                       # used Racklore but is not on the line list
NO_SHIFT = "No shift"

TRY_LABELS: Mapping[str, str] = {
    "show_qr": "Show the QR code at the line, so a scan opens the machine",
    "add_chat_channel": "Add the line's Slack or Teams channel, so techs can ask where they already are",
    "walkthrough": "Send the two-minute walkthrough link",
    "check_chat_channel": "Check the Slack or Teams channel is mapped to this line and the bot is installed",
    "check_channel": "Check this channel is set up for the line",
}


# ---- inputs ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class StopIn:
    id: str
    started_at: datetime
    ended_at: Optional[datetime]
    machine_id: Optional[str] = None


@dataclass(frozen=True)
class UseIn:
    id: str
    at: datetime
    kind: str
    channel: str
    user_key: Optional[str] = None             # None: no person known (a Slack / Teams question)
    machine_id: Optional[str] = None           # None: line-level use, counts for every machine
    ok: bool = True


@dataclass(frozen=True)
class MemberIn:
    user_key: str
    display_name: str
    role: str
    joined_at: datetime


# ---- outputs ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class HandledCount:
    stops: int
    handled: int
    handled_ids: tuple[str, ...]
    unhandled_ids: tuple[str, ...]
    source: str = SOURCE

    @property
    def share(self) -> Optional[float]:
        return round(self.handled / self.stops, 3) if self.stops else None


@dataclass(frozen=True)
class StopRow:
    id: str
    started_at: datetime
    ended_at: Optional[datetime]
    machine_id: Optional[str]
    shift: Optional[str]
    day: date
    handled: bool
    first_use_at: Optional[datetime]
    minutes_to_first_use: Optional[float]
    channels: tuple[str, ...]


@dataclass(frozen=True)
class GroupRow:
    key: str
    stops: int
    handled: int
    uses: int
    median_minutes: Optional[float]

    @property
    def share(self) -> Optional[float]:
        return round(self.handled / self.stops, 3) if self.stops else None


@dataclass(frozen=True)
class ChannelRow:
    channel: str
    label: str
    uses: int
    failures: int
    people: int


@dataclass(frozen=True)
class RoleRow:
    role: str
    members: int
    active: int
    uses: int


@dataclass(frozen=True)
class PersonRow:
    """Coaching view only (line owner and admins). Listed by name, never ranked."""
    user_key: str
    display_name: str
    role: str
    uses: int
    stops_helped: int
    last_used_at: Optional[datetime]
    channels: tuple[str, ...]


@dataclass(frozen=True)
class TryThis:
    key: str
    label: str


@dataclass(frozen=True)
class Nudge:
    rule: str
    audience: Literal["team", "coach"]
    title: str
    detail: str
    try_this: tuple[TryThis, ...]
    refs: tuple[str, ...]
    source: str = SOURCE


@dataclass(frozen=True)
class AdoptionReport:
    start: datetime
    end: datetime
    handled: HandledCount
    median_minutes: Optional[float]
    stops: tuple[StopRow, ...]
    by_shift: tuple[GroupRow, ...]
    by_day: tuple[GroupRow, ...]
    by_channel: tuple[ChannelRow, ...]
    by_role: tuple[RoleRow, ...]
    kinds: dict[str, int]
    coaching: bool
    people: Optional[tuple[PersonRow, ...]]
    nudges: tuple[Nudge, ...]
    source: str = SOURCE


# ---- handled with Racklore ---------------------------------------------------------------------------------------

def _stop_window(s: StopIn) -> tuple[datetime, datetime]:
    end = s.ended_at + GRACE_AFTER if s.ended_at is not None else s.started_at + OPEN_STOP_LIMIT
    return s.started_at - GRACE_BEFORE, end


def _uses_for(s: StopIn, uses: Sequence[UseIn]) -> list[UseIn]:
    a, b = _stop_window(s)
    return [u for u in uses if u.ok and a <= u.at <= b and (u.machine_id is None or s.machine_id is None
                                                             or u.machine_id == s.machine_id)]


def _sorted_stops(stops: Iterable[StopIn]) -> list[StopIn]:
    return sorted(stops, key=lambda s: (s.started_at, s.id))


def _sorted_uses(uses: Iterable[UseIn]) -> list[UseIn]:
    return sorted(uses, key=lambda u: (u.at, u.id))


def handled_with_racklore(stops: Iterable[StopIn], uses: Iterable[UseIn]) -> HandledCount:
    """How many of these stops were handled with Racklore (see the module rules). Brief 147 calls this too."""
    ss, us = _sorted_stops(stops), _sorted_uses(uses)
    done = [s.id for s in ss if _uses_for(s, us)]
    done_set = set(done)
    return HandledCount(stops=len(ss), handled=len(done), handled_ids=tuple(done),
                        unhandled_ids=tuple(s.id for s in ss if s.id not in done_set))


# ---- calendar ----------------------------------------------------------------------------------------------------

_HM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def calendar_from_rows(tz: Optional[str], shifts: Optional[Sequence[Mapping[str, Any]]]) -> Optional[shift_rules.Calendar]:
    """The line's stored shift calendar as a rules.shift.Calendar, or None when there is none or it cannot be used."""
    if not tz or not shifts:
        return None
    defs = []
    for x in shifts:
        a, b = _HM.match(str(x.get("start", ""))), _HM.match(str(x.get("end", "")))
        name = str(x.get("name", "")).strip()
        if not (a and b and name):
            return None
        defs.append(shift_rules.ShiftDef(name=name, start=time(int(a[1]), int(a[2])), end=time(int(b[1]), int(b[2]))))
    cal = shift_rules.Calendar(tz=tz, shifts=tuple(defs))
    try:
        shift_rules.validate_calendar(cal)
    except (shift_rules.ShiftCalendarError, ValueError):
        return None
    return cal


def _zone(cal: Optional[shift_rules.Calendar]):
    try:
        return ZoneInfo(cal.tz) if cal else ZoneInfo("UTC")
    except Exception:  # an unknown zone falls back to UTC; validate_calendar normally refuses it first
        return ZoneInfo("UTC")


# ---- the report --------------------------------------------------------------------------------------------------

def _median(xs: Sequence[float]) -> Optional[float]:
    return round(float(statistics.median(xs)), 1) if xs else None


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def compute(stops: Iterable[StopIn], uses: Iterable[UseIn], members: Iterable[MemberIn], *, start: datetime,
            end: datetime, now: datetime, calendar: Optional[shift_rules.Calendar] = None, chat_channel: bool = False,
            coach: bool = False, ever_used: Iterable[str] = ()) -> AdoptionReport:
    """Adoption on one line over [start, end).

    `uses` may include uses just outside the window (they can still handle a stop at its edge); only uses inside
    it are counted. `chat_channel`: the line has a Slack / Teams channel mapped. `coach`: the caller is the line
    owner or an admin, so the per-person coaching view and named nudges are included. `ever_used`: people known to
    have used Racklore before the window (so they are not "never used")."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    if end - start > MAX_WINDOW:
        raise ValueError(f"a window is at most {MAX_WINDOW.days} days")
    zone = _zone(calendar)
    all_uses = _sorted_uses(uses)
    in_win = [u for u in all_uses if start <= u.at < end]
    good = [u for u in in_win if u.ok]
    ss = [s for s in _sorted_stops(stops) if start <= s.started_at < end]
    mem = sorted({m.user_key: m for m in members}.values(), key=lambda m: (m.display_name.casefold(), m.user_key))
    role_of = {m.user_key: m.role for m in mem}

    # stops
    rows: list[StopRow] = []
    helped: dict[str, set[str]] = defaultdict(set)
    for s in ss:
        mine = _uses_for(s, all_uses)
        w = shift_rules.shift_at(calendar, s.started_at) if calendar else None
        first = mine[0] if mine else None
        mins = None if first is None else round(max(0.0, (first.at - s.started_at).total_seconds() / 60), 1)
        for u in mine:
            if u.user_key:
                helped[u.user_key].add(s.id)
        rows.append(StopRow(id=s.id, started_at=s.started_at, ended_at=s.ended_at, machine_id=s.machine_id,
                            shift=w.name if w else None, day=w.day if w else s.started_at.astimezone(zone).date(),
                            handled=first is not None, first_use_at=first.at if first else None,
                            minutes_to_first_use=mins,
                            channels=tuple(c for c in CHANNELS if any(u.channel == c for u in mine))))
    handled = handled_with_racklore(ss, all_uses)

    def group(key_rows: Mapping[str, list[StopRow]], key_uses: Mapping[str, int], order: Sequence[str]) -> tuple[GroupRow, ...]:
        out = []
        for k in order:
            rs = key_rows.get(k, [])
            out.append(GroupRow(key=k, stops=len(rs), handled=sum(r.handled for r in rs), uses=key_uses.get(k, 0),
                                median_minutes=_median([r.minutes_to_first_use for r in rs if r.handled])))
        return tuple(out)

    # by shift: every calendar shift (even with no stop), then stops outside any shift
    sh_rows: dict[str, list[StopRow]] = defaultdict(list)
    sh_uses: dict[str, int] = defaultdict(int)
    for r in rows:
        sh_rows[r.shift or NO_SHIFT].append(r)
    for u in good:
        w = shift_rules.shift_at(calendar, u.at) if calendar else None
        sh_uses[w.name if w else NO_SHIFT] += 1
    sh_order = [d.name for d in calendar.shifts] if calendar else []
    if NO_SHIFT in sh_rows or not calendar:
        sh_order.append(NO_SHIFT)

    # by day: days with a stop or a use
    day_rows: dict[str, list[StopRow]] = defaultdict(list)
    day_uses: dict[str, int] = defaultdict(int)
    for r in rows:
        day_rows[r.day.isoformat()].append(r)
    for u in good:
        w = shift_rules.shift_at(calendar, u.at) if calendar else None
        day_uses[(w.day if w else u.at.astimezone(zone).date()).isoformat()] += 1
    day_order = sorted(set(day_rows) | set(day_uses))

    # channels
    by_channel = tuple(ChannelRow(channel=c, label=CHANNEL_LABELS[c],
                                  uses=sum(1 for u in good if u.channel == c),
                                  failures=sum(1 for u in in_win if u.channel == c and not u.ok),
                                  people=len({u.user_key for u in good if u.channel == c and u.user_key}))
                       for c in CHANNELS)

    # roles
    uses_by_user: dict[str, list[UseIn]] = defaultdict(list)
    for u in good:
        if u.user_key:
            uses_by_user[u.user_key].append(u)
    by_role = []
    for role in (*ROLES, *sorted({m.role for m in mem} - set(ROLES)), OTHER_ROLE):
        people = [m for m in mem if m.role == role]
        if role == OTHER_ROLE:
            n_uses = sum(len(v) for k, v in uses_by_user.items() if k not in role_of)
            active = sum(1 for k in uses_by_user if k not in role_of)
        else:
            n_uses = sum(len(uses_by_user.get(m.user_key, [])) for m in people)
            active = sum(1 for m in people if uses_by_user.get(m.user_key))
        if people or n_uses:
            by_role.append(RoleRow(role=role, members=len(people), active=active, uses=n_uses))

    kinds = {k: sum(1 for u in good if u.kind == k) for k in KINDS}

    people_rows = None
    if coach:
        people_rows = tuple(PersonRow(user_key=m.user_key, display_name=m.display_name, role=m.role,
                                      uses=len(uses_by_user.get(m.user_key, [])),
                                      stops_helped=len(helped.get(m.user_key, ())),
                                      last_used_at=max((u.at for u in uses_by_user.get(m.user_key, [])), default=None),
                                      channels=tuple(c for c in CHANNELS
                                                     if any(u.channel == c for u in uses_by_user.get(m.user_key, []))))
                            for m in mem)

    nudges = (_shift_nudges(rows, chat_channel) + _never_used_nudges(mem, all_uses, set(ever_used), now, coach)
              + _channel_nudges(in_win))
    return AdoptionReport(start=start, end=end, handled=handled,
                          median_minutes=_median([r.minutes_to_first_use for r in rows if r.handled]),
                          stops=tuple(rows), by_shift=group(sh_rows, sh_uses, sh_order),
                          by_day=group(day_rows, day_uses, day_order), by_channel=by_channel, by_role=tuple(by_role),
                          kinds=kinds, coaching=coach, people=people_rows, nudges=tuple(nudges))


# ---- nudges ------------------------------------------------------------------------------------------------------

def _tries(*keys: str) -> tuple[TryThis, ...]:
    return tuple(TryThis(key=k, label=TRY_LABELS[k]) for k in keys)


def _shift_nudges(rows: Sequence[StopRow], chat_channel: bool) -> list[Nudge]:
    by: dict[str, list[StopRow]] = defaultdict(list)
    for r in rows:
        by[r.shift or NO_SHIFT].append(r)
    out = []
    for name in sorted(by):
        run: list[StopRow] = []
        for r in reversed(by[name]):
            if r.handled:
                break
            run.append(r)
        if len(run) < STREAK:
            continue
        run.reverse()
        where = "on this line" if name == NO_SHIFT else f"on the {name} shift"
        days = ", ".join(d.strftime("%a %d %b") for d in sorted({r.day for r in run}))
        tries = ("show_qr", "walkthrough") if chat_channel else ("show_qr", "add_chat_channel", "walkthrough")
        out.append(Nudge(rule="shift_no_use", audience="team",
                         title=f"{len(run)} stops in a row {where} with no use of Racklore",
                         detail=(f"Stops on {days}: nobody opened troubleshooting, rated an answer or logged a fix "
                                 "during them. Make it the easy thing to reach for at the next stop."),
                         try_this=_tries(*tries), refs=tuple(r.id for r in run)))
    return out


def _never_used_nudges(mem: Sequence[MemberIn], uses: Sequence[UseIn], ever_used: set[str], now: datetime,
                       coach: bool) -> list[Nudge]:
    used = {u.user_key for u in uses if u.ok and u.user_key} | ever_used
    idle = [m for m in mem if m.user_key not in used and m.joined_at <= now - NEVER_USED_AFTER]
    if not idle:
        return []
    days = NEVER_USED_AFTER.days
    if not coach:
        n = len(idle)
        return [Nudge(rule="never_used", audience="team",
                      title=f"{_plural(n, 'person', 'people')} on the line list {'has' if n == 1 else 'have'} not used "
                            "Racklore yet",
                      detail=(f"Added more than {days} days ago with no use since. The line owner sees who in the "
                              "coaching view; a short walkthrough at the start of a shift usually does it."),
                      try_this=_tries("walkthrough"), refs=())]
    return [Nudge(rule="never_used", audience="coach",
                  title=f"{m.display_name} has not used Racklore yet",
                  detail=(f"On the line list since {m.joined_at.date().isoformat()} ({m.role}). Coaching, not a "
                          "score: ask what gets in the way and send the walkthrough."),
                  try_this=_tries("walkthrough"), refs=(m.user_key,))
            for m in mem if m in idle]


def _channel_nudges(in_win: Sequence[UseIn]) -> list[Nudge]:
    out = []
    for c in CHANNELS:
        tried = [u for u in in_win if u.channel == c]
        failed = [u for u in tried if not u.ok]
        if len(failed) >= FAIL_MIN and 2 * len(failed) >= len(tried):
            label = CHANNEL_LABELS[c]
            out.append(Nudge(rule="channel_failing", audience="team",
                             title=f"{label} is failing: {len(failed)} of {len(tried)} tries did not get an answer",
                             detail=(f"People tried to use Racklore from {label} and it did not work, so they will "
                                     "stop trying. Fix the channel before the next stop."),
                             try_this=_tries("check_chat_channel" if c == "chat" else "check_channel"),
                             refs=tuple(u.id for u in failed)))
    return out


__all__ = [
    "AdoptionReport", "CHANNELS", "CHANNEL_LABELS", "ChannelRow", "FAIL_MIN", "GRACE_AFTER", "GRACE_BEFORE",
    "GroupRow", "HandledCount", "KINDS", "KIND_LABELS", "MAX_WINDOW", "MemberIn", "NEVER_USED_AFTER", "NO_SHIFT",
    "Nudge", "OPEN_STOP_LIMIT", "OTHER_ROLE", "PersonRow", "ROLES", "RULES_VERSION", "RoleRow", "SOURCE", "STREAK",
    "StopIn", "StopRow", "TRY_LABELS", "TryThis", "UseIn", "calendar_from_rows", "compute", "handled_with_racklore",
]
