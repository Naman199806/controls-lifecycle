"""My lines (brief 233): one card per owned line, and the fixed "needs me most" rule. No I/O, no AI.

``card`` reads one line's facts by attribute (see ``store.my_lines.LineFacts``); the page, the weekly owner summary and
the plant hub (brief 234) all use the same card. A number that has no data stays ``None``: it is never shown as zero.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable, Optional, Sequence

from rules import data_quality as dq
from rules import downtime as dt
from rules import kpi
from rules.my_team import overdue, project_health, result_facts

NORMAL_DAYS = 28                 # the days before this week that "normal" is read from
MIN_NORMAL_DAYS = 5              # fewer days with data than this: no normal yet
OVER_RATIO, OVER_MINUTES = 1.2, 10
ITEMS = 3

CHANGE_PTS, TICKET_PTS, PROJECT_PTS, DOWNTIME_PTS, OEE_PTS, STOP_PTS, TRUST_PTS = 5, 3, 3, 4, 4, 1, 2
STOPS_CAP = 10
RULE = (f"Needs me most = points, highest first; equal points go by line name. {CHANGE_PTS} points for each line book "
        f"change waiting on you, {TICKET_PTS} for each overdue ticket and each project at risk, {DOWNTIME_PTS} when "
        f"downtime today or this week is more than {round((OVER_RATIO - 1) * 100)}% and {OVER_MINUTES} minutes over "
        f"normal, {OEE_PTS} when OEE is under goal, {STOP_PTS} for each stop waiting for a reason (at most {STOPS_CAP}), "
        f"{TRUST_PTS} when the data says check this.")
NORMAL_RULE = (f"Normal is the average downtime a day over the {NORMAL_DAYS} days before this week, counting "
               f"only days with data (at least {MIN_NORMAL_DAYS}). Days are UTC.")


def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())


def _at(day: date, now: datetime) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=now.tzinfo)


def _over(value: Optional[float], normal: Optional[float]) -> bool:
    return value is not None and normal is not None and value > normal * OVER_RATIO and value - normal >= OVER_MINUTES


def downtime(records: Any, data_days: set[date], now: datetime) -> dict[str, Any]:
    """Today, the week since Monday and a normal day, all from ``rules.downtime`` and all from the source that counts
    the week (UTC days)."""
    today = now.date()
    monday = week_start(today)
    this_week = [d for d in data_days if monday <= d <= today]
    week_choice = dt.choose(records, _at(monday, now), now)
    source = week_choice.source if week_choice.source != dt.NONE else None
    before = [d for d in data_days if monday - timedelta(days=NORMAL_DAYS) <= d < monday]
    normal = None
    if len(before) >= MIN_NORMAL_DAYS:
        past = dt.choose(records, _at(monday - timedelta(days=NORMAL_DAYS), now), _at(monday, now), prefer=source)
        if source is None or past.source == source:     # a changed source is not a normal to compare with
            normal = round(past.minutes / len(before), 1)
    now_day = None
    if today in data_days:
        now_day = dt.choose(records, _at(today, now), now, prefer=source).minutes if now > _at(today, now) else 0.0
    week = week_choice.minutes if this_week else None
    week_normal = None if normal is None or not this_week else round(normal * len(this_week), 1)
    return {"today": now_day, "week": week, "normal_day": normal, "week_normal": week_normal,
            "today_over": _over(now_day, normal), "week_over": _over(week, week_normal),
            "source": week_choice.source, "week_start": _at(monday, now), "until": now,
            "other": None if week_choice.other is None else
            {"source": week_choice.other.source, "minutes": week_choice.other.minutes,
             "stops": week_choice.other.stops}}


def biggest_loss(records: Any, names: dict[str, str], now: datetime) -> Optional[dict[str, Any]]:
    """The (machine, reason) with the most downtime this week (``rules.kpi.pareto``)."""
    start = _at(week_start(now.date()), now)
    if now <= start:
        return None
    chosen = dt.choose(records, start, now)
    stops = [kpi.Stop(line_id=None, machine_id=x.machine_id, start=x.started_at, end=x.ended_at, planned=False,
                      reason_code=x.reason_code, reason_text=x.reason_text) for x in chosen.records]
    top = kpi.pareto(stops, "machine_reason", start=start, end=now)
    if not top:
        return None
    p = top[0]
    named = names.get(p.machine_id) if p.machine_id else None
    named = named or next((x.machine_name for x in chosen.records if x.machine_id == p.machine_id), None)
    return {"label": p.reason_text or p.reason_code or p.label, "machine_id": p.machine_id,
            "machine_name": named, "minutes": round(float(p.minutes), 1)}


def trust(inputs: Any, now: datetime) -> dict[str, Any]:
    """The line's OEE trust label (brief 214) for the last 24 hours."""
    if inputs is None or not inputs.connection_ids:
        return {"status": "not_enough_data", "label": "Not enough data",
                "reasons": ["No live connection is turned on for this line."], "gaps": [], "minutes_affected": 0.0}
    a = dq.assess_inputs(inputs, start=now - timedelta(hours=24), end=now, now=now)
    t = a.kpis["oee"]
    return {"status": t.status, "label": t.label, "reasons": list(t.reasons),
            "gaps": [{"start": x, "end": y, "minutes": round((y - x).total_seconds() / 60, 1)} for x, y in t.gaps],
            "minutes_affected": t.minutes_affected}


def _plural(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def card(f: Any, now: datetime) -> dict[str, Any]:
    today = now.date()
    line = str(f.line_id)
    down = oee = loss = connect = None
    if f.ever:
        records = getattr(f, "records", None) or dt.from_log(f.events)
        down = downtime(records, f.data_days, now)
        oee = {"value": f.oee, "goal": f.oee_goal,
               "below": f.oee is not None and f.oee_goal is not None and f.oee < f.oee_goal}
        loss = biggest_loss(records, f.machines, now)
    else:
        what = ("The connection is on but no production or stop data has arrived yet." if f.connected else
                "Connect this line's data: a live connection or a MES production and downtime export.")
        connect = {"message": what, "href": f"/lines/{line}/data"}
    late = [t for t in f.tickets if overdue(t, today)]
    risky = [(p, why) for p in f.projects if (why := project_health(p, today)[2])]
    checked = trust(f.dq, now)
    why: list[str] = []
    score = 0
    if f.changes:
        score += CHANGE_PTS * len(f.changes)
        why.append(f"{_plural(len(f.changes), 'line book change')} waiting on you")
    if late:
        score += TICKET_PTS * len(late)
        why.append(_plural(len(late), "overdue ticket"))
    if risky:
        score += PROJECT_PTS * len(risky)
        why.append(f"{_plural(len(risky), 'project')} at risk")
    if down and (down["today_over"] or down["week_over"]):
        score += DOWNTIME_PTS
        why.append("downtime over normal")
    if oee and oee["below"]:
        score += OEE_PTS
        why.append("OEE under goal")
    if f.stops_waiting:
        score += STOP_PTS * min(f.stops_waiting, STOPS_CAP)
        why.append(f"{_plural(f.stops_waiting, 'stop')} waiting for a reason")
    if checked["status"] == "check":
        score += TRUST_PTS
        why.append("data needs a check")
    return {
        "line_id": line, "name": f.name, "plant_id": str(f.plant_id), "plant_name": f.plant_name,
        "owner": None if f.owner_id is None else {"user_id": str(f.owner_id), "name": f.owner_name, "department": f.department},
        "has_data": bool(f.ever), "connect": connect, "downtime": down, "oee": oee, "biggest_loss": loss,
        "stops_waiting": f.stops_waiting,
        "overdue_tickets": {"count": len(late), "items": [
            {"id": str(t.id), "title": f"#{t.number} {t.title}", "detail": f"Due {t.due_on.isoformat()}",
             "href": f"/tickets/{t.id}"} for t in sorted(late, key=lambda t: (t.due_on, t.number))]},
        "projects_at_risk": {"count": len(risky), "items": [
            {"id": str(p.id), "title": p.title, "detail": reason, "href": f"/projects/{p.id}"} for p, reason in risky]},
        "changes_waiting": {"count": len(f.changes), "items": [
            {"id": str(c["id"]), "title": f"{c['ref']} {c['title']}", "detail": "Waiting on you",
             "href": f"/book/changes/{c['id']}"} for c in f.changes]},
        "trust": checked, "machine_id": (loss or {}).get("machine_id") or (str(f.first_machine) if f.first_machine else None),
        "score": score, "why": why,
    }


def rank(cards: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(cards, key=lambda c: (-c["score"], c["name"].lower(), c["line_id"]))


def wins(projects: Iterable[Any], tickets: Iterable[Any], *, today: date,
         facts: Callable[..., tuple] = result_facts) -> list[dict[str, Any]]:
    """This week's verified wins: projects finished with an ``improved`` result, then verified tickets."""
    monday = week_start(today)
    out = []
    for p in projects:
        if p.completed_on is None or not monday <= p.completed_on <= today or not p.result:
            continue
        label, minutes, _ = facts(p.result, p.actual_cost, None)
        if label == "improved":
            out.append({"id": str(p.id), "title": p.title, "href": f"/projects/{p.id}", "minutes_per_day": minutes})
    out += [{"id": str(t.id), "title": f"Ticket #{t.number} {t.title}", "href": f"/tickets/{t.id}", "minutes_per_day": None}
            for t in tickets if t.status == "verified" and monday <= t.verified_on <= today]
    return out


def _num(v: Optional[float], unit: str = "") -> str:
    return "no data yet" if v is None else f"{v:g}{unit}"


def summary(cards: Sequence[dict[str, Any]], *, app_url: str) -> Optional[tuple[str, str]]:
    """(subject, body) of the Monday message: the same cards, in the same order. None with no lines."""
    if not cards:
        return None
    out: list[str] = []
    for c in cards:
        out.append(f"{c['name']} ({c['plant_name']})")
        if c["connect"]:
            out.append(f"  {c['connect']['message']}")
        else:
            d, o, loss = c["downtime"], c["oee"], c["biggest_loss"]
            out.append(f"  Downtime today: {_num(d['today'], ' min')} (normal {_num(d['normal_day'], ' min')}); "
                       f"this week: {_num(d['week'], ' min')} (normal {_num(d['week_normal'], ' min')})")
            out.append(f"  OEE: {_num(o['value'], '%')}; goal {'not set' if o['goal'] is None else _num(o['goal'], '%')}")
            out.append("  Biggest loss: " + (f"{loss['label']}, {loss['minutes']:g} min" if loss else "none this week"))
        out += [f"  Stops waiting for a reason: {c['stops_waiting']}",
                f"  Overdue tickets: {c['overdue_tickets']['count']}",
                f"  Projects at risk: {c['projects_at_risk']['count']}",
                f"  Line book changes waiting on you: {c['changes_waiting']['count']}",
                f"  Data: {c['trust']['label']}", ""]
    out.append(f"Open my lines: {app_url.rstrip('/')}/my-lines")
    return f"Your lines this week: {len(cards)}", "\n".join(out)
