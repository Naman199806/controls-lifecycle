"""Pilot command center (brief 306): Racklore staff's one page per pilot. Platform admin only, read-only, no AI.

Platform admin (scope ``admin``):
GET /admin/pilot-command                  every running or finished pilot with its worst risk and go / no-go (cursor paged)
GET /admin/pilot-command/{plan_id}        health, adoption, value, support, go / no-go checklist and risks
GET /admin/pilot-command/{plan_id}/note   the weekly note for the customer sponsor, as text to edit and send ourselves

The plant is never asked and never emailed: everything is read from records we already hold. Every risk, checklist
answer and sentence of the note comes from the fixed rules in this file (``RULES_SOURCE``) over ``rules.impact``
(brief 140), ``rules.pilot_scorecard`` (brief 278) and ``rules.pricing`` (the agreed success criteria).
Adoption is counted per role and per team, **never per person**: the store aggregates before anything is returned.
Nothing here writes, and nothing touches a PLC, MES or CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from statistics import median
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

import store
import store.pilot_command  # noqa: F401  (registers store.pilot_command; store/__init__.py is lead-owned)
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import downtime as rule
from rules import impact as ri
from rules import pilot_scorecard as rs
from rules import pricing

from .. import downtime as downtime_api
from ..db import get_engine
from ..deps import require

router = APIRouter(tags=["pilot-command"])
ADMIN = Depends(require("admin"))

NO_DATA_AFTER = timedelta(hours=4)
ROLE_QUIET_DAYS = 5
ACTIVE_DAYS = 7
CURRENT_DAYS = 28                 # "now" for the KPIs: the last four weeks of the pilot
MIN_CURRENT_DAYS = 7
WORSE_PCT = 10.0
ROLE_LABEL = {"owner": "Line owners", "engineer": "Engineers", "maintenance": "Maintenance", "operator": "Operators",
              "viewer": "Viewers", "contractor": "Contractors"}
RULES_SOURCE = (
    f"Racklore pilot command rules 306-1: no data for {NO_DATA_AFTER.seconds // 3600} h; no weekly review closed this "
    f"week (from the first full week); a role on the line's member list with no activity for {ROLE_QUIET_DAYS} days; a "
    f"KPI more than {WORSE_PCT:g}% worse than its baseline over the last {CURRENT_DAYS} pilot days. Baseline and value "
    "from rules.pilot_scorecard and rules.impact.")

Severity = Literal["red", "amber"]
Rag = Literal["green", "amber", "red"]
Check = Literal["go", "no_go", "unknown"]


# ---- shapes -------------------------------------------------------------------------------------------------------

class PilotCommandItem(BaseModel):
    plan_id: str
    tenant: str
    plant: str
    line: str
    start: date
    end: date
    ended: bool
    week: int
    weeks_total: int
    status: Rag
    risks: int
    top_risk: Optional[str]
    decision: Literal["go", "no_go", "not_yet"]


class PilotCommandList(BaseModel):
    items: list[PilotCommandItem]
    next_cursor: Optional[str]


class PilotCommandData(BaseModel):
    state: Literal["ok", "stale", "none"]
    newest_data_at: Optional[datetime]
    connections_on: int
    connections_fresh: int
    collector_heartbeat_at: Optional[datetime]
    collectors: int
    guard_fires_7d: int
    last_guard_at: Optional[datetime]


class PilotCommandGroup(BaseModel):
    name: str
    people: int
    active: int
    last_active_on: Optional[date]


class PilotCommandWork(BaseModel):
    captures: int
    tickets_closed: int
    cmms_closed: int
    handovers_signed: int


class PilotCommandAdoption(BaseModel):
    roles: list[PilotCommandGroup]
    teams: list[PilotCommandGroup]
    this_week: PilotCommandWork
    pilot_to_date: PilotCommandWork
    review_held_this_week: bool
    reviews_held: int
    full_weeks: int


class PilotCommandKpi(BaseModel):
    key: str
    label: str
    unit: str
    baseline: Optional[float]
    now: Optional[float]
    change_pct: Optional[float]
    direction: Literal["better", "worse", "flat", "unknown"]


class PilotCommandCriterion(BaseModel):
    key: str
    label: str
    target: float
    unit: str
    value: Optional[float]
    looks_met: Optional[bool]
    confirmed_met: Optional[bool]


class PilotCommandValue(BaseModel):
    baseline_from: date
    baseline_to: date
    baseline_locked: bool
    now_from: date
    now_to: date
    kpis: list[PilotCommandKpi]
    criteria: list[PilotCommandCriterion]
    recovered_minutes: Optional[float]
    confidence: Literal["none", "low", "moderate", "good"]
    confidence_words: str
    message: str
    downtime: Optional[downtime_api.DowntimeOut] = Field(
        default=None, description="Downtime of the current window, from the record rules.downtime picks")
    baseline_source: Optional[downtime_api.SourceName] = None


class PilotCommandSupport(BaseModel):
    open_tickets: int
    urgent_tickets: int
    overdue_tickets: int
    requests_open: int
    requests_unanswered: int
    requests_total: int
    median_first_reply_hours: Optional[float]
    oldest_unanswered_hours: Optional[float]


class PilotCommandRisk(BaseModel):
    rule: Literal["no_data", "no_weekly_review", "role_inactive", "kpi_worse"]
    severity: Severity
    message: str
    action: str
    href: str


class PilotCommandCheck(BaseModel):
    key: Literal["criteria", "data", "reviews", "adoption", "value", "support"]
    label: str
    state: Check
    detail: str


class PilotCommandPage(BaseModel):
    plan_id: str
    tenant: str
    plant: str
    line: str
    start: date
    end: date
    ended: bool
    as_of: date
    week: int
    weeks_total: int
    status: Rag
    data: PilotCommandData
    adoption: PilotCommandAdoption
    value: PilotCommandValue
    support: PilotCommandSupport
    risks: list[PilotCommandRisk]
    checklist: list[PilotCommandCheck]
    decision: Literal["go", "no_go", "not_yet"]
    rules_source: str


class PilotCommandNote(BaseModel):
    subject: str
    text: str
    written_by: str = "Fixed rules, from the records. No AI wording."
    sent_by_racklore: bool = False


# ---- seams --------------------------------------------------------------------------------------------------------

@contextmanager
def admin_session() -> Iterator[Any]:
    """Service session (staff read across tenants; every query names the tenant). Overridable in tests."""
    with store.service_session(get_engine()) as ss:
        yield ss


def get_command_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


def _store() -> Any:
    return store.pilot_command


def _need_admin(principal: Any) -> None:
    """Belt and braces: the dependency already checked the scope; a platform admin holds `admin`."""
    if not principal.has_scope("admin"):
        raise HTTPException(403, "Not allowed to perform this action")


# ---- rules --------------------------------------------------------------------------------------------------------

def _midnight(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _aware(t: Optional[datetime]) -> Optional[datetime]:
    return None if t is None else (t if t.tzinfo else t.replace(tzinfo=timezone.utc))


def _n(x: float) -> str:
    return f"{x:,.1f}".removesuffix(".0")


def _plural(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def week_numbers(start: date, end: date, day: date) -> tuple[int, int]:
    """(this pilot week, weeks in the pilot), both at least 1; a week is 7 days from the start."""
    total = max(1, (end - start).days // 7 + 1)
    return min(max((day - start).days // 7 + 1, 1), total), total


def data_health(rec: Any, now: datetime) -> PilotCommandData:
    on = [_aware(seen) for status, seen in rec.connections if status == "on"]
    seen = [t for t in (*on, _aware(rec.live_seen)) if t is not None]
    newest = max(seen) if seen else None
    feeds = len(on) + rec.live_sources
    state: Literal["ok", "stale", "none"] = (
        "none" if not feeds else "stale" if newest is None or now - newest >= NO_DATA_AFTER else "ok")
    return PilotCommandData(
        state=state, newest_data_at=newest, connections_on=len(on),
        connections_fresh=sum(1 for t in on if t is not None and now - t < NO_DATA_AFTER),
        collector_heartbeat_at=_aware(rec.heartbeat), collectors=rec.collectors, guard_fires_7d=rec.guard_fires,
        last_guard_at=_aware(rec.last_guard_at))


def _group(g: Any, name: str) -> PilotCommandGroup:
    last = _aware(g.last_at)
    return PilotCommandGroup(name=name, people=g.people, active=g.active,
                             last_active_on=None if last is None else last.date())


def quiet_roles(roles: list[Any], *, start: date, now: datetime) -> list[tuple[str, Optional[datetime]]]:
    """Roles with no activity for ``ROLE_QUIET_DAYS`` days. A role (or a pilot) younger than that is not judged."""
    limit = now - timedelta(days=ROLE_QUIET_DAYS)
    if _midnight(start) > limit:
        return []
    out = []
    for g in roles:
        since, last = _aware(g.since), _aware(g.last_at)
        if (since is None or since <= limit) and (last is None or last < limit):
            out.append((ROLE_LABEL.get(g.name, g.name), last))
    return out


def _stop(x: Any) -> ri.ImpactStop:
    return ri.ImpactStop(start=_aware(x.started_at), end=_aware(x.ended_at), machine=x.machine_id,
                         fault_code=x.reason_code, ref=f"{x.source}:{x.id}")


def baseline_window(base: Any, start: date) -> tuple[ri.ImpactWindow, Optional[rs.BaselineLock]]:
    """The locked or captured baseline and when it was fixed, or the 30 days before go-live with no lock."""
    v = {} if base is None else base.values
    try:
        since, until = date.fromisoformat(str(v["since"])), date.fromisoformat(str(v["until"]))
        captured = date.fromisoformat(str(v["captured_at"])[:10])
        window = ri.ImpactWindow(since, until)
    except (KeyError, ValueError):
        window, _ = ri.pilot_windows(start, start)
        return window, None
    who = "a person on the plant's account" if base.locked_by else "the pilot tracker"
    return window, rs.BaselineLock(since, until, _midnight(captured), who)


def _kpi(key: str, label: str, unit: str, before: Optional[float], after: Optional[float]) -> PilotCommandKpi:
    """Every KPI here is lower-is-better."""
    pct = None
    direction: Literal["better", "worse", "flat", "unknown"] = "unknown"
    if before is not None and after is not None:
        if before > 0:
            pct = round((after - before) / before * 100, 1)
            direction = "worse" if pct > WORSE_PCT else "better" if pct < -WORSE_PCT else "flat"
        else:
            direction = "worse" if after > 0 else "flat"
    return PilotCommandKpi(key=key, label=label, unit=unit, baseline=before, now=after, change_pct=pct,
                           direction=direction)


def _bounds(w: ri.ImpactWindow) -> tuple[datetime, datetime]:
    return _midnight(w.start), _midnight(w.end + timedelta(days=1))


def value(p: Any, records: Any, base: Any, crit: list[Any], today: date) -> PilotCommandValue:
    window, lock = baseline_window(base, p.start)
    now_end = max(min(today, p.end), p.start)
    now_start = max(p.start, now_end - timedelta(days=CURRENT_DAYS - 1))
    now_window = ri.ImpactWindow(now_start, now_end)
    b, n, changed = rule.choose_pair(records, _bounds(window), _bounds(now_window))
    # the pilot to date is counted from the baseline's record when that still covers it (module docstring of the rule)
    to_date = rule.choose(records, _midnight(p.start), _midnight(max(min(today, p.end), p.start) + timedelta(days=1)),
                          prefer=b.source if b.source != rule.NONE else None)
    unplanned = list({x.ref: x for x in (_stop(x) for x in (*b.records, *to_date.records))}.values())
    switched = changed or rule.NONE not in (b.source, to_date.source) and b.source != to_date.source
    kpis: list[PilotCommandKpi] = []
    if window.end < now_start:
        comparable = (not changed and b.stops >= ri.MIN_STOPS and today >= p.start
                      and now_window.days >= MIN_CURRENT_DAYS)
        month = ri.DAYS_PER_MONTH

        def per_month(x: float, days: int) -> Optional[float]:
            return round(x / days * month, 1) if comparable else None

        def repeats(d: Any, w: ri.ImpactWindow) -> int:
            return rule.repeats(d.records, *_bounds(w), ri.REPEAT_DAYS)

        kpis = [
            _kpi("downtime_minutes", "Stop minutes per 30 days", "min", per_month(b.minutes, window.days),
                 per_month(n.minutes, now_window.days)),
            _kpi("stops", "Stops per 30 days", "stops", per_month(b.stops, window.days),
                 per_month(n.stops, now_window.days)),
            _kpi("mttr", "Mean time to repair", "min",
                 b.mttr_minutes if comparable and n.stops >= ri.MIN_STOPS else None,
                 n.mttr_minutes if comparable and n.stops >= ri.MIN_STOPS else None),
            _kpi("repeat_stops", "Repeat stops per 30 days", "stops", per_month(repeats(b, window), window.days),
                 per_month(repeats(n, now_window), now_window.days)),
        ]
    criteria = []
    for c in crit:
        known = pricing.CRITERIA_BY_KEY.get(c.key)
        if known is None:
            continue
        criteria.append(PilotCommandCriterion(
            key=c.key, label=known.label(c.target), target=c.target, unit=known.unit, value=c.value,
            looks_met=pricing.suggest_met(c.key, c.target, c.value), confirmed_met=c.met))

    recovered, confidence = None, "none"
    words = "No baseline was locked before go-live, so there is no before-and-after to lean on."
    message = "Capture the baseline on the pilot tracker; only one fixed before go-live can be compared."
    if lock is not None and switched:
        words = "The record changed since the baseline, so nothing is converted and there is no recovered figure."
        message = (f"The source changed: the baseline is counted {rule.source_words([b.source])}, the pilot "
                   f"{rule.source_words([to_date.source])}.")
    elif lock is not None:
        other = [rs.OtherDownDay(_aware(x.started_at).date(), "planned stop") for x in records.events if x.planned]
        card = rs.score_line(rs.LineInput(str(p.line_id), p.line, unplanned, other_down=other), lock, p.start,
                             min(today, p.end))
        recovered, confidence = card.recovered_minutes, card.confidence
        words, message = card.confidence_words, card.message
    locked = lock is not None and rs.check_lock(lock, p.start) is None
    return PilotCommandValue(baseline_from=window.start, baseline_to=window.end, baseline_locked=locked,
                             now_from=now_start, now_to=now_end, kpis=kpis, criteria=criteria,
                             recovered_minutes=recovered, confidence=confidence, confidence_words=words,
                             message=message, downtime=downtime_api.out(n), baseline_source=b.source)


def support(rec: Any, now: datetime) -> PilotCommandSupport:
    closed = ("fixed", "wont_fix")
    replies = [(_aware(r) - _aware(c)).total_seconds() / 3600 for c, r, _ in rec.requests if r is not None]
    waiting = [(now - _aware(c)).total_seconds() / 3600 for c, r, st in rec.requests
               if r is None and st not in closed]
    return PilotCommandSupport(
        open_tickets=rec.open_tickets, urgent_tickets=rec.urgent_tickets, overdue_tickets=rec.overdue_tickets,
        requests_open=sum(1 for *_, st in rec.requests if st not in closed), requests_unanswered=len(waiting),
        requests_total=len(rec.requests), median_first_reply_hours=round(median(replies), 1) if replies else None,
        oldest_unanswered_hours=round(max(waiting), 1) if waiting else None)


def risks(p: Any, *, now: datetime, data: PilotCommandData, quiet: list[tuple[str, Optional[datetime]]],
          review_this_week: bool, val: PilotCommandValue) -> list[PilotCommandRisk]:
    """Only for a pilot that is running today: a finished or future pilot has nothing to act on."""
    today = now.date()
    if p.status != "active" or not p.start <= today <= p.end:
        return []
    weekly = f"/admin/pilots/{p.plan_id}"
    out: list[PilotCommandRisk] = []
    if data.state != "ok":
        msg = ("Nothing is connected on this line, so no data is arriving." if data.state == "none" else
               "No data for 4 hours or more." if data.newest_data_at is None else
               f"No data since {data.newest_data_at:%d %b %H:%M} UTC, 4 hours or more.")
        out.append(PilotCommandRisk(rule="no_data", severity="red", message=msg,
                                    action="Check the collector and connections", href="/admin/health"))
    if not review_this_week and p.start <= today - timedelta(days=today.weekday()):
        out.append(PilotCommandRisk(rule="no_weekly_review", severity="amber",
                                    message="No weekly review has been held this week.",
                                    action="Book it from the weekly check-in", href=weekly))
    for name, last in quiet:
        since = "no activity recorded" if last is None else f"nothing since {last:%d %b}"
        out.append(PilotCommandRisk(rule="role_inactive", severity="amber",
                                    message=f"{name}: {since} ({ROLE_QUIET_DAYS} days or more).",
                                    action="Raise it on the weekly call", href=weekly))
    for k in val.kpis:
        if k.direction == "worse":
            pct = "" if k.change_pct is None else f" by {_n(k.change_pct)}%"
            out.append(PilotCommandRisk(
                rule="kpi_worse", severity="red",
                message=f"{k.label} is worse than the baseline{pct}: {_n(k.baseline or 0)} before, {_n(k.now or 0)} now.",
                action="Go through the stops on the weekly check-in", href=weekly))
    return out


def checklist(*, val: PilotCommandValue, data: PilotCommandData, held: int, full_weeks: int, roles: list[Any],
              quiet: list[tuple[str, Optional[datetime]]], sup: PilotCommandSupport) -> list[PilotCommandCheck]:
    """The end-of-pilot go / no-go. Each line is a fixed rule; the decision stays ours and the sponsor's."""
    def item(key: str, label: str, state: Check, detail: str) -> PilotCommandCheck:
        return PilotCommandCheck(key=key, label=label, state=state, detail=detail)

    failed = sum(1 for c in val.criteria if c.confirmed_met is False)
    met = sum(1 for c in val.criteria if c.confirmed_met is True)
    crit: Check = "no_go" if failed else "go" if val.criteria and met == len(val.criteria) else "unknown"
    reviews: Check = "unknown" if not full_weeks else "go" if held >= full_weeks - 1 else "no_go"
    worth: Check = ("unknown" if val.recovered_minutes is None else "go" if val.recovered_minutes > 0 else "no_go")
    return [
        item("criteria", "Agreed success criteria confirmed met", crit,
             f"{met} of {len(val.criteria)} confirmed met, {failed} confirmed not met." if val.criteria
             else "No success criteria are agreed on the pilot plan."),
        item("data", "Data arriving from the line", "go" if data.state == "ok" else "no_go",
             {"ok": "Data arrived in the last 4 hours.", "stale": "No data for 4 hours or more.",
              "none": "Nothing is connected."}[data.state]),
        item("reviews", "Weekly review held (at most one week missed)", reviews,
             f"Held in {held} of {_plural(full_weeks, 'full week')}." if full_weeks else "No full week yet."),
        item("adoption", "Every role on the line active", "unknown" if not roles else "no_go" if quiet else "go",
             "No one is on the line's member list." if not roles else
             f"Quiet: {', '.join(n for n, _ in quiet)}." if quiet else
             f"No role has been quiet for {ROLE_QUIET_DAYS} days."),
        item("value", "Downtime recovered against the locked baseline", worth, val.message),
        item("support", "Every request to Racklore answered", "no_go" if sup.requests_unanswered else "go",
             f"{_plural(sup.requests_unanswered, 'request')} waiting for a reply." if sup.requests_unanswered
             else "Nothing is waiting for a reply."),
    ]


def decide(checks: list[PilotCommandCheck]) -> Literal["go", "no_go", "not_yet"]:
    states = {c.state for c in checks}
    return "no_go" if "no_go" in states else "not_yet" if "unknown" in states else "go"


def build(s: Any, p: Any, now: datetime) -> PilotCommandPage:
    st = _store()
    today = now.date()
    as_of = min(max(today, p.start), p.end)
    until = now + timedelta(seconds=1)
    monday = today - timedelta(days=today.weekday())
    start_at = _midnight(p.start)
    data = data_health(st.data_health(s, p, since=now - timedelta(days=ACTIVE_DAYS)), now)
    roles = st.role_activity(s, p, recent=now - timedelta(days=ACTIVE_DAYS), until=until)
    teams = st.team_activity(s, p, recent=now - timedelta(days=ACTIVE_DAYS), until=until)
    weeks = st.review_weeks(s, p, since=p.start - timedelta(days=p.start.weekday()))
    base = st.baseline(s, p)
    window, _ = baseline_window(base, p.start)
    records = st.records(s, p, since=_midnight(min(window.start, p.start)),
                         until=min(until, _midnight(p.end + timedelta(1))))
    val = value(p, records, base, st.criteria(s, p), today)
    sup = support(st.support(s, p, today=today), now)
    quiet = quiet_roles(roles, start=p.start, now=now)
    full_weeks = max(0, ((min(today, p.end + timedelta(days=1)) - p.start).days) // 7)
    held = min(len(weeks), full_weeks)
    found = risks(p, now=now, data=data, quiet=quiet, review_this_week=monday in weeks, val=val)
    checks = checklist(val=val, data=data, held=held, full_weeks=full_weeks, roles=roles, quiet=quiet, sup=sup)
    week, total = week_numbers(p.start, p.end, today)
    status: Rag = "red" if any(r.severity == "red" for r in found) else "amber" if found else "green"

    def totals(since: datetime) -> PilotCommandWork:
        w = st.work(s, p, since=since, until=until)
        return PilotCommandWork(captures=w.captures, tickets_closed=w.tickets_closed, cmms_closed=w.cmms_closed,
                                handovers_signed=w.handovers_signed)

    adoption = PilotCommandAdoption(
        roles=[_group(g, ROLE_LABEL.get(g.name, g.name)) for g in roles], teams=[_group(g, g.name) for g in teams],
        this_week=totals(max(start_at, _midnight(monday))), pilot_to_date=totals(start_at),
        review_held_this_week=monday in weeks, reviews_held=held, full_weeks=full_weeks)
    return PilotCommandPage(
        plan_id=str(p.plan_id), tenant=p.tenant, plant=p.plant, line=p.line, start=p.start, end=p.end,
        ended=p.status == "ended" or today > p.end, as_of=as_of, week=week, weeks_total=total, status=status,
        data=data, adoption=adoption, value=val, support=sup, risks=found, checklist=checks, decision=decide(checks),
        rules_source=RULES_SOURCE)


# ---- the weekly note ----------------------------------------------------------------------------------------------

_NEXT = {
    "no_data": "Get data flowing from the line again.",
    "no_weekly_review": "Hold this week's review together.",
    "role_inactive": "Help the quieter roles get started.",
    "kpi_worse": "Go through the stops behind the numbers that moved the wrong way.",
}


def weekly_note(page: PilotCommandPage) -> PilotCommandNote:
    """Facts from the page, chosen by rules. Nothing about other customers, no person, no claim the rules cannot back."""
    a, v, d = page.adoption, page.value, page.data
    w = a.this_week
    subject = f"{page.plant} · {page.line}: pilot week {page.week} of {page.weeks_total}"
    lines = ["Hello,", "", f"Here is week {page.week} of {page.weeks_total} of the pilot on {page.line}, "
             f"as of {page.as_of:%d %b %Y}.", "", "Data"]
    lines.append({"ok": "- Data is arriving from the line.",
                  "stale": "- Data has stopped arriving from the line; we are checking it.",
                  "none": "- No live connection is running on the line yet."}[d.state])
    lines += ["", "Use this week"]
    lines += [f"- {r.name}: {r.active} of {r.people} active" for r in a.roles] or ["- No team members added yet."]
    lines.append(f"- {_plural(w.captures, 'floor capture')}, "
                 f"{_plural(w.tickets_closed + w.cmms_closed, 'work order')} closed, "
                 f"{_plural(w.handovers_signed, 'handover')} signed")
    lines.append("- Weekly review held" if a.review_held_this_week else "- Weekly review not held yet")
    lines += ["", "Results against the baseline"]
    if v.recovered_minutes is None:
        lines.append(f"- No before-and-after figure yet. {v.message}")
    else:
        lines.append(f"- {v.message}")
    lines.append(f"- Confidence: {v.confidence_words}")
    lines += [f"- {c.label}: " + ("no value yet" if c.value is None else f"{_n(c.value)} so far")
              + ("" if c.confirmed_met is None else " (confirmed met)" if c.confirmed_met else " (confirmed not met)")
              for c in v.criteria]
    if page.support.requests_total:
        lines += ["", "Your requests to us",
                  f"- {page.support.requests_total} raised, {page.support.requests_open} still open"]
    todo = list(dict.fromkeys(_NEXT[r.rule] for r in page.risks))
    if todo:
        lines += ["", "Next week"] + [f"- {t}" for t in todo]
    lines += ["", "Regards,", "Racklore"]
    return PilotCommandNote(subject=subject, text="\n".join(lines))


# ---- routes -------------------------------------------------------------------------------------------------------

def _one(plan_id: UUID, now: datetime) -> PilotCommandPage:
    with admin_session() as s:
        p = _store().get_pilot(s, plan_id)
        if p is None:
            raise HTTPException(404, "No pilot with that id")
        return build(s, p, now)


@router.get("/admin/pilot-command", response_model=PilotCommandList)
def list_pilot_command(cursor: Optional[str] = Query(None, max_length=64), limit: int = Query(20, ge=1, le=50),
                       now: datetime = Depends(get_command_now), principal=ADMIN) -> PilotCommandList:
    _need_admin(principal)
    try:
        after = None if cursor is None else UUID(cursor)
    except ValueError as e:
        raise HTTPException(422, "cursor is not valid") from e
    with admin_session() as s:
        got = _store().list_pilots(s, after=after, limit=limit + 1)
        items = []
        for p in got[:limit]:
            page = build(s, p, now)
            items.append(PilotCommandItem(
                plan_id=page.plan_id, tenant=page.tenant, plant=page.plant, line=page.line, start=page.start,
                end=page.end, ended=page.ended, week=page.week, weeks_total=page.weeks_total, status=page.status,
                risks=len(page.risks), top_risk=page.risks[0].message if page.risks else None,
                decision=page.decision))
    nxt = str(got[limit - 1].plan_id) if len(got) > limit else None
    return PilotCommandList(items=items, next_cursor=nxt)


@router.get("/admin/pilot-command/{plan_id}", response_model=PilotCommandPage)
def get_pilot_command(plan_id: UUID, now: datetime = Depends(get_command_now), principal=ADMIN) -> PilotCommandPage:
    _need_admin(principal)
    return _one(plan_id, now)


@router.get("/admin/pilot-command/{plan_id}/note", response_model=PilotCommandNote)
def get_pilot_note(plan_id: UUID, now: datetime = Depends(get_command_now), principal=ADMIN) -> PilotCommandNote:
    """The draft for the customer's sponsor. We edit it and send it ourselves; nothing is sent from here."""
    _need_admin(principal)
    return weekly_note(_one(plan_id, now))


__all__ = ["admin_session", "get_command_now", "router"]
