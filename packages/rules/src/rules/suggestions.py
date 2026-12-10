"""One suggestions inbox (brief 154): thin adapters that turn existing rule outputs into cards a person accepts or
rejects in the Review queue.

A suggestion is: kind, line, title, a one-sentence why, the records it cites, the proposed action (a page to open,
pre-filled), and a status (open, accepted, rejected with a reason, expired). Each adapter decides with a rule that
already exists; nothing here is new judgement:

* ``repeat_stop``: a repeat stop is the impact rule's (``rules.impact``, brief 140): same machine, same fault code,
  at most ``REPEAT_DAYS`` (14) days after the one before. ``REPEATS_FOR_REPORT`` (2) or more repeats of one fault on
  one machine in the last ``LOOKBACK_DAYS`` (30) suggest a problem report (brief 89). Planned stops never count. A
  stop with no fault code uses its reason text, folded the same way, so free-text stop logs still group.
* ``pm_change``: an open PM recommendation of the PM optimiser (``rules.reliability``, brief 94) that changes
  something (extend, shorten, add, remove) and has enough data. "Keep" and "not enough data" are not suggestions.
  Brief 156's PM audit flags join as a second source when it merges.
* ``spare_at_risk``: a spares recommendation (``rules.spares``, brief 61) for a part installed on the line with
  priority critical or high and a shortfall above zero.
* ``week_change``: unplanned stop minutes per machine and fault this week (the 7 days before ``as_of``) against
  the 7 days before that, by ``rules.kpi.pareto``. A change counts only if it passes brief 157's fixed threshold:
  at least ``WEEK_MIN_STOPS`` (3) stops this week and a rise of at least ``WEEK_MIN_PCT`` (30%) or
  ``WEEK_MIN_MINUTES`` (60) minutes. Drivers are change records (PLC changes, approved changes, parameter events)
  on that machine, or line-wide, in the 7 days before the week or during it; "No driver found in the records" when
  none. Brief 157's ``rules.what_changed`` replaces this adapter's computation when it merges.

``plan_sync`` keeps the inbox clean, and is the only place that decides what a run writes:

* **Dedupe.** The same finding (``dedupe_key``) is never suggested twice while one is open: the open card is
  refreshed (its why and citations follow the latest records) instead.
* **Expiry.** An open card whose finding is no longer in the records when its producer runs again expires
  (``EXPIRED_NOT_FOUND``). One that no run refreshed for ``EXPIRE_DAYS`` (21) expires (``EXPIRED_STALE``). A
  producer that failed this run expires nothing of its kind.
* **Quiet after a decision.** A finding a person accepted (they are acting on it) or rejected is not suggested
  again for ``QUIET_DAYS`` (28).

Titles are built here from the computed facts. AI may only rephrase a title; it never decides a card, its why or
its citations. Accepting a card opens a page; nothing in the plant or the app changes until a person acts there.
Read-only toward plant systems. Pure: no clock, no I/O, no LLM. Never says a part is compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Mapping, Optional, Sequence
from urllib.parse import quote, urlencode

from .impact import REPEAT_DAYS
from .kpi import Stop, pareto

METHOD_VERSION = "suggestions-1"
Kind = Literal["repeat_stop", "pm_change", "spare_at_risk", "week_change"]
KINDS: tuple[str, ...] = ("repeat_stop", "pm_change", "spare_at_risk", "week_change")
KIND_LABEL = {"repeat_stop": "Repeat stops", "pm_change": "PM to change", "spare_at_risk": "Spare at risk",
              "week_change": "What changed this week"}
STATUSES = ("open", "accepted", "rejected", "expired")

LOOKBACK_DAYS = 30
REPEATS_FOR_REPORT = 2
PM_ACTIONS = ("extend", "shorten", "add", "remove")
SPARE_PRIORITIES = ("critical", "high")
WEEK_DAYS = 7
WEEK_MIN_STOPS = 3
WEEK_MIN_PCT = 30.0
WEEK_MIN_MINUTES = 60.0
DRIVER_DAYS = 7
EXPIRE_DAYS = 21
QUIET_DAYS = 28
MAX_PER_KIND = 25
MAX_CITATIONS = 12
MAX_TITLE = 200
MAX_WHY = 500
MAX_KEY = 300
EXPIRED_NOT_FOUND = "No longer found in the records"
EXPIRED_STALE = f"Not refreshed for {EXPIRE_DAYS} days"

RULE = {
    "repeat_stop": (f"Repeat stop: same machine, same fault code, at most {REPEAT_DAYS} days after the one before "
                    f"(rules.impact, brief 140). {REPEATS_FOR_REPORT} or more repeats in {LOOKBACK_DAYS} days suggest "
                    "a problem report (brief 89)."),
    "pm_change": "PM optimiser recommendation with enough failure data (rules.reliability, brief 94).",
    "spare_at_risk": ("Spares rule (rules.spares, brief 61): priority critical or high with a shortfall, for a part "
                      "installed on this line."),
    "week_change": (f"This week against the week before (rules.kpi.pareto): at least {WEEK_MIN_STOPS} stops and a rise "
                    f"of {WEEK_MIN_PCT:.0f}% or {WEEK_MIN_MINUTES:.0f} minutes (brief 157's threshold)."),
}


# ---- the card ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Citation:
    ref: str                            # "<table>:<id>", e.g. "downtime_event:..." or "work_order:..."
    label: str


@dataclass(frozen=True)
class SuggestionAction:
    label: str
    href: str                           # an app page, pre-filled through its query string


@dataclass(frozen=True)
class Draft:
    kind: str
    line_id: str
    dedupe_key: str
    title: str
    why: str
    citations: tuple[Citation, ...]
    action: SuggestionAction
    rule: str


def _cut(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _draft(kind: str, line_id: str, key: str, title: str, why: str, cites: Sequence[Citation],
           action: SuggestionAction) -> Draft:
    return Draft(kind=kind, line_id=str(line_id), dedupe_key=_cut(f"{kind}:{key}", MAX_KEY), title=_cut(title, MAX_TITLE),
                 why=_cut(why, MAX_WHY), citations=tuple(cites)[:MAX_CITATIONS], action=action, rule=RULE[kind])


def _fault_key(code: Optional[str], text: Optional[str]) -> str:
    return " ".join((code or text or "").split()).upper()


def _day(t: datetime) -> str:
    return f"{t:%b} {t.day}"


def _when(t: datetime) -> str:
    return f"{_day(t)} {t:%H:%M}"


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _sentence(text: str) -> str:
    text = " ".join(str(text).split()).rstrip(".")
    return f"{text}." if text else ""


# ---- repeat stops worth a problem report ---------------------------------------------------------------------

def repeat_stop_suggestions(line_id: str, stops: Sequence[Stop], machine_names: Mapping[str, str], *,
                            as_of: datetime) -> list[Draft]:
    lo = _utc(as_of) - timedelta(days=LOOKBACK_DAYS)
    groups: dict[tuple[str, str], list[Stop]] = {}
    for s in sorted(stops, key=lambda x: (_utc(x.start), x.ref)):
        if s.planned or not s.machine_id or not (lo <= _utc(s.start) < _utc(as_of)):
            continue
        key = _fault_key(s.reason_code, s.reason_text)
        if key:
            groups.setdefault((s.machine_id, key), []).append(s)
    out = []
    for (mid, key), got in groups.items():
        repeats = sum(1 for a, b in zip(got, got[1:]) if _utc(b.start) - _utc(a.start) <= timedelta(days=REPEAT_DAYS))
        if repeats < REPEATS_FOR_REPORT:
            continue
        label = (got[-1].reason_code or got[-1].reason_text or key).strip()
        machine = machine_names.get(mid) or "this machine"
        why = (f"{label} stopped {machine} {len(got)} times in the last {LOOKBACK_DAYS} days; {repeats} of them came "
               f"back within {REPEAT_DAYS} days of the one before.")
        q = urlencode({"machine": mid, "code": label, "source": "machine"}, quote_via=quote)
        out.append((len(got), _draft("repeat_stop", line_id, f"{mid}:{key}", f"Open a problem report: {label} on {machine}",
                                     why, [Citation(s.ref, f"Stop on {_when(_utc(s.start))}") for s in got],
                                     SuggestionAction("Open an incident", f"/incidents/new?{q}"))))
    out.sort(key=lambda x: (-x[0], x[1].dedupe_key))
    return [d for _, d in out]


# ---- PMs to change -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PmRec:
    id: str
    machine_id: str
    machine: str
    title: str
    action: str
    current_interval_days: Optional[int]
    proposed_interval_days: Optional[int]
    data_status: str
    rule_id: str
    status: str
    reasons: tuple[str, ...] = ()
    evidence: tuple[tuple[str, str], ...] = ()          # (ref, label)


def _interval(r: PmRec) -> str:
    a, b = r.current_interval_days, r.proposed_interval_days
    if a and b:
        return f" ({a} to {b} days)"
    if b:
        return f" (every {b} days)"
    if a:
        return f" (every {a} days now)"
    return ""


def pm_change_suggestions(line_id: str, recs: Sequence[PmRec]) -> list[Draft]:
    out = []
    for r in recs:
        if r.status != "proposed" or r.data_status != "ok" or r.action not in PM_ACTIONS:
            continue
        why = _sentence(r.reasons[0]) if r.reasons else f"Rule {r.rule_id}."
        cites = [Citation(f"pm_recommendation:{r.id}", f"PM recommendation ({r.rule_id})")]
        cites += [Citation(ref, label) for ref, label in r.evidence if ref]
        href = f"/machines/{quote(str(r.machine_id), safe='')}/pm?view=recommendations&rec={quote(str(r.id), safe='')}"
        out.append(_draft("pm_change", line_id, str(r.id),
                          f"{r.action.capitalize()} PM on {r.machine}: {r.title}{_interval(r)}", why, cites,
                          SuggestionAction("Review the PM change", href)))
    return out


# ---- spares at risk ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SpareRisk:
    catalog_number: str
    description: Optional[str]
    priority: str
    shortfall: int
    target_qty: int
    on_shelf: int
    installed_qty: int
    lifecycle_status: str
    action: str
    reasons: tuple[str, ...] = ()
    devices: tuple[tuple[str, str], ...] = ()           # (ref, label) of the devices on this line


def spare_suggestions(line_id: str, plant_id: str, items: Sequence[SpareRisk]) -> list[Draft]:
    out = []
    for i in items:
        if i.priority not in SPARE_PRIORITIES or i.shortfall <= 0:
            continue
        reason = f": {_sentence(i.reasons[0])}" if i.reasons else "."
        why = f"{i.on_shelf} on the shelf against a target of {i.target_qty}{reason}"
        q = urlencode({"plant": plant_id, "catalog": i.catalog_number}, quote_via=quote)
        out.append(_draft("spare_at_risk", line_id, i.catalog_number,
                          f"Buy {i.shortfall} more {i.catalog_number} ({i.priority})", why,
                          [Citation(ref, label) for ref, label in i.devices],
                          SuggestionAction("Open spares", f"/spares?{q}")))
    return out


# ---- what changed this week ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class ChangeRec:
    ref: str                            # "plc_change:<id>", "change_request:<id>", "parameter_event:<id>"
    when: datetime
    title: str
    machine_id: Optional[str] = None    # None: line-wide


def week_start(as_of: datetime) -> date:
    """The date the compared week starts (``as_of`` minus 7 days); part of the card's dedupe key."""
    return (_utc(as_of) - timedelta(days=WEEK_DAYS)).date()


def week_change_suggestions(line_id: str, stops: Sequence[Stop], machine_names: Mapping[str, str],
                            changes: Sequence[ChangeRec], *, as_of: datetime) -> list[Draft]:
    end = _utc(as_of)
    start = end - timedelta(days=WEEK_DAYS)
    prev_start = start - timedelta(days=WEEK_DAYS)
    now_rows = pareto(stops, "machine_reason", start=start, end=end)
    before = {r.key: r.minutes for r in pareto(stops, "machine_reason", start=prev_start, end=start)}
    out = []
    for r in now_rows:
        was = before.get(r.key, 0.0)
        rise = r.minutes - was
        pct = (rise / was * 100.0) if was > 0 else float("inf")
        if r.events < WEEK_MIN_STOPS or rise <= 0 or not (pct >= WEEK_MIN_PCT or rise >= WEEK_MIN_MINUTES):
            continue
        mid = r.machine_id
        machine = machine_names.get(mid or "") or ("the line" if not mid else "this machine")
        reason = r.reason_code or r.reason_text or "unplanned stops"
        drivers = sorted((c for c in changes
                          if (c.machine_id is None or c.machine_id == mid)
                          and start - timedelta(days=DRIVER_DAYS) <= _utc(c.when) < end),
                         key=lambda c: (_utc(c.when), c.ref))
        said = (" Came after: " + "; ".join(f"{c.title} on {_day(_utc(c.when))}" for c in drivers[:3]) + "."
                if drivers else " No driver found in the records.")
        why = (f"{reason} on {machine}: {_plural(r.events, 'stop')} this week, {was:.0f} to {r.minutes:.0f} minutes "
               f"against the week before.{said}")
        key = _fault_key(r.reason_code, r.reason_text)
        mine = [s for s in sorted(stops, key=lambda x: (_utc(x.start), x.ref))
                if not s.planned and s.machine_id == mid and _fault_key(s.reason_code, s.reason_text) == key
                and start <= _utc(s.start) < end and s.ref]
        cites = [Citation(c.ref, f"{c.title} ({_day(_utc(c.when))})") for c in drivers]
        cites += [Citation(s.ref, f"Stop on {_when(_utc(s.start))}") for s in mine]
        href = f"/machines/{quote(mid, safe='')}/history" if mid else f"/lines/{quote(str(line_id), safe='')}"
        out.append(_draft("week_change", line_id, f"{mid or 'line'}|{key}:{start.date().isoformat()}",
                          f"Downtime up on {machine}: {reason} ({was:.0f} to {r.minutes:.0f} min)", why, cites,
                          SuggestionAction("Open the stop history", href)))
    return out


# ---- sync ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Existing:
    """A stored suggestion of the line, as ``plan_sync`` needs it."""
    id: str
    kind: str
    dedupe_key: str
    status: str
    expires_at: datetime
    decided_at: Optional[datetime] = None


@dataclass(frozen=True)
class SyncPlan:
    create: list[Draft] = field(default_factory=list)
    refresh: list[tuple[str, Draft]] = field(default_factory=list)      # (existing id, latest draft)
    expire: list[tuple[str, str]] = field(default_factory=list)         # (existing id, reason)
    expires_at: Optional[datetime] = None                               # for created and refreshed cards


def plan_sync(drafts: Sequence[Draft], existing: Sequence[Existing], *, as_of: datetime,
              kinds_run: set[str] | frozenset[str]) -> SyncPlan:
    """What one run writes for one line: create, refresh, expire. ``kinds_run``: producers that ran without error."""
    now = _utc(as_of)
    seen: set[str] = set()
    per_kind: dict[str, int] = {}
    unique: list[Draft] = []
    for d in drafts:
        if d.dedupe_key in seen or per_kind.get(d.kind, 0) >= MAX_PER_KIND:
            continue
        seen.add(d.dedupe_key)
        per_kind[d.kind] = per_kind.get(d.kind, 0) + 1
        unique.append(d)
    open_by_key = {e.dedupe_key: e for e in existing if e.status == "open"}
    quiet = {e.dedupe_key for e in existing if e.status in ("accepted", "rejected") and e.decided_at is not None
             and now - _utc(e.decided_at) < timedelta(days=QUIET_DAYS)}
    plan = SyncPlan(expires_at=now + timedelta(days=EXPIRE_DAYS))
    for d in unique:
        if d.dedupe_key in open_by_key:
            plan.refresh.append((open_by_key[d.dedupe_key].id, d))
        elif d.dedupe_key not in quiet:
            plan.create.append(d)
    for e in open_by_key.values():
        if e.dedupe_key in seen:
            continue
        if e.kind in kinds_run:
            plan.expire.append((e.id, EXPIRED_NOT_FOUND))
        elif _utc(e.expires_at) <= now:
            plan.expire.append((e.id, EXPIRED_STALE))
    return plan


__all__ = [
    "EXPIRED_NOT_FOUND", "EXPIRED_STALE", "EXPIRE_DAYS", "KINDS", "KIND_LABEL", "LOOKBACK_DAYS", "MAX_PER_KIND",
    "METHOD_VERSION", "QUIET_DAYS", "REPEATS_FOR_REPORT", "RULE", "STATUSES", "ChangeRec", "Citation", "Draft",
    "Existing", "PmRec", "SpareRisk", "SuggestionAction", "SyncPlan", "pm_change_suggestions", "plan_sync",
    "repeat_stop_suggestions", "spare_suggestions", "week_change_suggestions", "week_start",
]
