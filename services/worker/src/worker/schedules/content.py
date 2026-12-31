"""What each scheduled report says. Every number is computed here by fixed rules; a model may only word them.

* production figures: ``rules.shift.rollup`` (output, plan share, unplanned downtime as a time union, OEE per
  ISO 22400-2 via ``rules.kpi``) over the line's imported MES counts and stops;
* incidents, voice entries, work due, critical faults, spares and bulletins: plain counts from ``store``.

Each figure keeps an id and its source, so a reader (and the AI wording, which must cite ids) can trace every
number. Nothing here says a part is compatible or safe to install; nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, time
from typing import Any, Optional, Sequence

SRC_DOWNTIME = "rules.downtime: unplanned stop minutes added up over machines; docs/impact-method.md"
SRC_ROLLUP = "rules.shift.rollup: MES counts and stops; OEE per ISO 22400-2 (rules.kpi)"
SRC_PLAN = "rules.shift.planned_for: planned output per shift x share of the shift in the window"
SRC_INCIDENTS = "incident log (brief 88): incidents by start and resolve time"
SRC_VOICE = 'incident timeline entries made by the voice button (data.via = "voice")'
SRC_WORK = "incident actions by due date, open incidents, PM tasks past their interval"
SRC_STOREROOM = "storeroom: quantity on hand below the minimum set for the item"
SRC_OEM = "OEM portal field stats, anonymised (k >= 3 plants)"
AI_LABEL_NONE = "Figures from fixed rules"


@dataclass(frozen=True)
class Fig:
    id: str
    label: str
    text: str
    value: Any
    source: str

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "text": self.text, "value": self.value, "source": self.source}


@dataclass(frozen=True)
class Line:
    text: str
    cites: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    kind: str
    title: str
    period: str                          # human period, e.g. "2026-12-08 Early" or "2026-W50"
    figures: tuple[Fig, ...]
    link: str
    lines: tuple[Line, ...] = ()
    ai_status: str = "none"              # none (alerts), ok, not_configured, failed, no_figures
    ai_label: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)

    def data(self) -> dict[str, Any]:
        return {"title": self.title, "period": self.period, "link": self.link,
                "figures": [f.as_dict() for f in self.figures],
                "summary": [{"text": ln.text, "cites": list(ln.cites)} for ln in self.lines],
                "ai_status": self.ai_status, "ai_label": self.ai_label, **self.extra}


# ---- formatting ---------------------------------------------------------------------------------------------

def pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def mins(m: float) -> str:
    return f"{round(m, 1):g}"


def _hm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def rules_calendar(cal: Any):
    """A rules.shift.Calendar from a stored line calendar (``tz, shifts [{name, start, end}], planned_output``)."""
    from rules import shift as rs

    return rs.Calendar(tz=cal.tz, shifts=tuple(rs.ShiftDef(name=str(x["name"]).strip(), start=_hm(x["start"]),
                                                           end=_hm(x["end"])) for x in cal.shifts),
                       planned_output=cal.planned_output)


# ---- figures ------------------------------------------------------------------------------------------------

def production_figures(periods: Sequence[Any], stops: Sequence[Any], *, start: datetime, end: datetime,
                       planned: Optional[int], down: Sequence[Any], prefix: str = "",
                       unread: Sequence[Any] = ()) -> list[Fig]:
    """Output vs plan and OEE over [start, end) from rules.shift.rollup; downtime and stops from ``down``, the
    ``rules.downtime`` choice of each line (brief 357)."""
    from rules import shift as rs
    from rules import signals as sg

    missed = sg.parts_not_read(unread, [(start, end)])              # brief 383: rows of rules.signals' own shape
    r = rs.rollup(periods, stops, start=start, end=end, planned_output=planned, safety_events=0,
                  safety_reported=False, spec_flags=0, spc_flags=0, parts_not_read=missed)
    made = r.good + (missed["good"] if missed else 0)
    inside, across = sg.not_read_words(missed)
    out: list[Fig] = []
    if r.has_counts:
        if r.planned_output:
            out.append(Fig(f"{prefix}output", "Output", f"Output {made} good units of {r.planned_output} planned "
                                                        f"({pct(r.attainment)}){inside}{across}", made,
                           f"{SRC_ROLLUP}; {SRC_PLAN}"))
        else:
            out.append(Fig(f"{prefix}output", "Output", f"Output {made} good units (no plan set){inside}{across}", made,
                           SRC_ROLLUP))
        if r.oee is not None:
            out.append(Fig(f"{prefix}oee", "OEE", f"OEE {pct(r.oee)}: availability {pct(r.availability)}, "
                                                  f"performance {pct(r.performance)}, quality {pct(r.quality)}",
                           round(r.oee, 4), SRC_ROLLUP))
    else:
        out.append(Fig(f"{prefix}output", "Output", "No production counts imported for this period", None, SRC_ROLLUP))
    minutes, count = downtime_totals(down)
    from rules.downtime import source_words

    out.append(Fig(f"{prefix}downtime", "Downtime",
                   f"Downtime {mins(minutes)} min in {count} stops, {source_words(d.source for d in down)}",
                   minutes, SRC_DOWNTIME))
    return out


def downtime_totals(down: Sequence[Any]) -> tuple[float, int]:
    """Lines added up: each line was counted from one source."""
    return round(sum(d.minutes for d in down), 1), sum(d.stops for d in down)


def incident_figures(counts: Any, voice: int, *, prefix: str = "") -> list[Fig]:
    out = [Fig(f"{prefix}incidents", "Incidents", f"Incidents opened {counts.opened}, resolved {counts.resolved}, "
                                                  f"open now {counts.open_now}", counts.opened, SRC_INCIDENTS)]
    if counts.critical_opened:
        out.append(Fig(f"{prefix}critical", "Critical faults", f"Critical faults opened {counts.critical_opened}",
                       counts.critical_opened, SRC_INCIDENTS))
    out.append(Fig(f"{prefix}voice", "Voice entries", f"Voice entries {voice}", voice, SRC_VOICE))
    return out


# ---- reports ------------------------------------------------------------------------------------------------

def shift_end_report(*, line_id: Any, line_name: str, shift_name: str, shift_day: str, start: datetime,
                     end: datetime, periods: Sequence[Any], stops: Sequence[Any], planned: Optional[int],
                     counts: Any, voice: int, down: Sequence[Any], unread: Sequence[Any] = ()) -> Report:
    figs = (production_figures(periods, stops, start=start, end=end, planned=planned, down=down, unread=unread)
            + incident_figures(counts, voice))
    return Report(kind="shift_end", title=f"End of shift: {line_name}, {shift_name}",
                  period=f"{shift_day} {shift_name} ({start.strftime('%H:%M')}-{end.strftime('%H:%M')} UTC)",
                  figures=tuple(figs), link=f"/lines/{line_id}/shifts",
                  extra={"line_id": str(line_id), "window": [start.isoformat(), end.isoformat()]})


def line_daily_report(*, per_line: Sequence[tuple[Any, list[Fig]]], start: datetime, end: datetime,
                      period: str) -> Report:
    """One digest over the member's lines; figure ids are prefixed per line (l1-, l2-, ...)."""
    figs: list[Fig] = []
    for line, line_figs in per_line:
        figs += [replace(f, text=f"{line.name}: {f.text}", label=f"{line.name} · {f.label}") for f in line_figs]
    names = ", ".join(line.name for line, _ in per_line)
    first = per_line[0][0] if per_line else None
    return Report(kind="line_daily", title=f"Daily line digest: {names}", period=period, figures=tuple(figs),
                  link=f"/lines/{first.id}" if first else "/lines",
                  extra={"line_ids": [str(line.id) for line, _ in per_line],
                         "window": [start.isoformat(), end.isoformat()]})


def plant_weekly_report(*, plant_name: str, plant_id: Any, plant_figs: list[Fig],
                        per_line: Sequence[tuple[Any, float, int]], period: str, start: datetime,
                        end: datetime) -> Report:
    """KPIs for the plant plus the story behind them: the line with the most downtime and the line
    with the most incidents (fixed rules pick them; ties go to the line name)."""
    figs = list(plant_figs)
    if per_line:
        worst = sorted(per_line, key=lambda x: (-x[1], x[0].name))[0]
        if worst[1] > 0:
            figs.append(Fig("worst-downtime", "Most downtime", f"Most downtime: {worst[0].name}, "
                                                              f"{mins(worst[1])} min", worst[1], SRC_DOWNTIME))
        most = sorted(per_line, key=lambda x: (-x[2], x[0].name))[0]
        if most[2] > 0:
            figs.append(Fig("most-incidents", "Most incidents", f"Most incidents opened: {most[0].name}, {most[2]}",
                            most[2], SRC_INCIDENTS))
    return Report(kind="plant_weekly", title=f"Weekly plant story: {plant_name}", period=period, figures=tuple(figs),
                  link="/plant", extra={"plant_id": str(plant_id), "window": [start.isoformat(), end.isoformat()]})


def my_work_report(*, work: Any, day: str, line_names: Sequence[str]) -> Report:
    figs = [Fig("open-incidents", "Open incidents", f"Open incidents on my lines {work.open_incidents}",
                work.open_incidents, SRC_WORK),
            Fig("due-today", "Actions due today", f"Actions due today {work.actions_due_today}",
                work.actions_due_today, SRC_WORK),
            Fig("overdue", "Overdue actions", f"Overdue actions {work.actions_overdue}", work.actions_overdue, SRC_WORK),
            Fig("pm-due", "PM due", f"PM tasks due {work.pm_due}", work.pm_due, SRC_WORK)]
    scope = ", ".join(line_names) or "my lines"
    return Report(kind="my_work", title=f"My work today: {scope}", period=day, figures=tuple(figs), link="/my-work")


@dataclass(frozen=True)
class Alert:
    type: str            # critical_fault | bulletin | spare_below_min | connection_down
    group: str           # one alert, whatever the channel (dedupe and the flood count)
    title: str
    text: str
    link: str
    line_ids: tuple[str, ...] = ()
    figure: Optional[Fig] = None


def critical_fault_alert(f: Any) -> Alert:
    where = f.machine_name or f.line_name or "the line"
    code = f" ({f.fault_code})" if f.fault_code else ""
    return Alert(type="critical_fault", group=f"critical:{f.id}", title=f"Critical fault: {f.title}",
                 text=f"Critical fault on {where}{code}: {f.title}. Started {f.started_at.strftime('%Y-%m-%d %H:%M')} UTC.",
                 link=f"/incidents/{f.id}", line_ids=(str(f.line_id),) if f.line_id else ())


def bulletin_alert(b: Any) -> Alert:
    return Alert(type="bulletin", group=f"bulletin:{b.id}:{b.version}", title=f"Service bulletin: {b.title}",
                 text=f"{b.oem_name} published a {b.severity} service bulletin for {b.model}: {b.title}.",
                 link=f"/library/publications/{b.id}", line_ids=tuple(str(x) for x in b.line_ids))


def spare_alert(sp: Any) -> Alert:
    fig = Fig("on-hand", "On hand", f"{sp.part}: {sp.quantity} on hand, minimum {sp.min_qty}", sp.quantity,
              SRC_STOREROOM)
    return Alert(type="spare_below_min", group=f"spare:{sp.id}:{sp.quantity}", title=f"Spare below minimum: {sp.part}",
                 text=fig.text + ".", link="/storeroom", figure=fig)


@dataclass(frozen=True)
class ConnectionDown:
    """A live connection (brief 113) that is on and down: the collector reported down, or nothing arrived."""
    id: Any
    line_id: Any
    line_name: Optional[str]
    endpoint_label: str
    since: Optional[datetime]    # when the outage started (the down event, else the last value seen)
    reason: str


def connection_down_alert(c: ConnectionDown) -> Alert:
    """One alert per outage: the group carries the outage start, so a later outage alerts again."""
    where = c.line_name or "the line"
    since = f" since {c.since.strftime('%Y-%m-%d %H:%M')} UTC" if c.since else ""
    return Alert(type="connection_down", group=f"connection_down:{c.id}:{c.since.isoformat() if c.since else 'unknown'}",
                 title=f"Connection down: {c.endpoint_label} ({where})",
                 text=f"The live connection {c.endpoint_label} on {where} is down{since}: {c.reason}. "
                      "KPIs for the line stop updating until it is back.",
                 link=f"/settings/integrations/connections?id={c.id}",
                 line_ids=(str(c.line_id),) if c.line_id else ())


@dataclass(frozen=True)
class IdentityChanged:
    """A connection that is on whose source now says it is something else (brief 377)."""
    id: Any
    line_id: Any
    line_name: Optional[str]
    endpoint_label: str
    at: datetime
    kind: str
    before: dict
    after: dict


_IDENTITY_KINDS = {"another_device": "it looks like another device", "software_updated": "its software was updated",
                   "certificate": "it has a new certificate",
                   "changed": "what it says about itself changed, and it offers nothing that tells whether it is the "
                              "same device"}


def _said(who: dict) -> str:
    """The source's own words for an alert. No serial number (it stays on the page), and no character a chat tool
    would read as a mention or a link: a device chooses these words."""
    words = [who.get(f) for f in ("manufacturer", "product", "version", "broker")] + list(who.get("nodes") or [])[:3]
    text = " ".join(str(w) for w in words if w)
    return "".join(c for c in text if c not in "<>[]()@`*|")[:200] or "no name"


def identity_changed_alert(c: IdentityChanged) -> Alert:
    """One alert per change: the group carries when it happened."""
    where = c.line_name or "the line"
    more = [word for f, word in (("serial", "serial number"), ("certificate", "certificate"))
            if c.before.get(f) and c.after.get(f) and c.before[f] != c.after[f]]
    also = f" The {' and '.join(more)} changed; open the connection to see before and after." if more else ""
    return Alert(type="connection_identity", group=f"connection_identity:{c.id}:{c.at.isoformat()}",
                 title=f"Source changed: {c.endpoint_label} ({where})",
                 text=f"The source of {c.endpoint_label} on {where} changed at {c.at.strftime('%Y-%m-%d %H:%M')} UTC: "
                      f"{_IDENTITY_KINDS[c.kind]}. Before: {_said(c.before)}. Now: {_said(c.after)}.{also} "
                      "This is what the source reports about itself. Values keep coming; nothing is blocked.",
                 link=f"/settings/integrations/connections?id={c.id}",
                 line_ids=(str(c.line_id),) if c.line_id else ())


@dataclass(frozen=True)
class PlantPcProblem:
    """One open problem of a plant's collector PC (brief 367), past the night rule."""
    tenant_id: Any
    site: str
    kind: str
    opened_at: str
    urgent: bool                  # it was urgent at some point: a new notice then, and only then
    message: str
    steps: tuple[str, ...]


def plant_pc_alert(p: PlantPcProblem) -> Alert:
    """One alert per problem; one more if it becomes urgent. The same three steps the pages show."""
    level = "urgent" if p.urgent else "warn"
    steps = " ".join(f"{i}. {s}" for i, s in enumerate(p.steps, 1))
    return Alert(type="plant_pc_urgent" if p.urgent else "plant_pc",
                 group=f"plant_pc:{p.site}:{p.kind}:{p.opened_at}:{level}", title=f"Plant PC ({p.site}): {p.message}",
                 text=f"{p.message} What to do: {steps}", link=f"/trust/status/{p.tenant_id}")


def alert_report(a: Alert) -> Report:
    figs = (a.figure,) if a.figure else ()
    return Report(kind="alert", title=a.title, period="now", figures=figs, link=a.link,
                  lines=(Line(a.text, tuple(f.id for f in figs)),),
                  extra={"alert_type": a.type, "group": a.group, "line_ids": list(a.line_ids)})


def alert_digest_report(items: Sequence[Any], *, reason: str) -> Report:
    """One message for alerts that were held (more than 5 in an hour, or quiet hours)."""
    why = "quiet hours" if reason == "quiet" else "more than 5 alerts in an hour"
    n = len(items)
    lines = tuple(Line(f"{d.subject}", ()) for d in items[:50])
    fig = Fig("held", "Alerts", f"{n} alerts held ({why})", n, "notification delivery log")
    return Report(kind="alert_digest", title=f"{n} alerts while you were away" if reason == "quiet"
                  else f"{n} alerts in the last hour", period="digest", figures=(fig,), link="/notifications",
                  lines=lines, extra={"reason": reason, "bundled": [str(d.id) for d in items]})


def oem_monthly_report(*, org_name: str, stats: Sequence[Any], period: str) -> Report:
    figs = [Fig("events", "Field events", f"Field events reported {sum(s.event_count for s in stats)}",
                sum(s.event_count for s in stats), SRC_OEM)]
    for i, s in enumerate(stats[:5], 1):
        value = f", value {s.value:g}" if s.value is not None else ""
        figs.append(Fig(f"stat-{i}", s.kind, f"{s.model} {s.kind.replace('_', ' ')} {s.key}: {s.event_count} events "
                                             f"across {s.plant_count} plants{value}", s.event_count, SRC_OEM))
    return Report(kind="oem_monthly", title=f"Monthly field stats: {org_name}", period=period, figures=tuple(figs),
                  link="/oem")


# ---- wording (AI optional) ----------------------------------------------------------------------------------

def word(report: Report, llm: Optional[Any]) -> Report:
    """Let the AI word the figures (cited, numbers checked); without it, the figures speak for themselves."""
    from ai.features.digest import LABEL, DigestInput, Figure, write_digest

    if report.kind in ("alert", "alert_digest"):
        return report
    inp = DigestInput(kind=report.kind, title=report.title, period=report.period,
                      figures=tuple(Figure(id=f.id, label=f.label, text=f.text) for f in report.figures))
    res = write_digest(llm, inp)
    if res.ai_status == "ok" and res.lines:
        return replace(report, lines=tuple(Line(x.text, x.cites) for x in res.lines), ai_status="ok", ai_label=LABEL)
    return replace(report, ai_status=res.ai_status, ai_label=AI_LABEL_NONE)


def render_text(report: Report, app_url: str) -> str:
    """Plain text for email, Teams, Slack and the in-app inbox: summary with figure refs, then the figures."""
    out = [report.title, report.period, ""]
    if report.lines:
        if report.ai_status == "ok":
            out.append(f"Summary ({report.ai_label})")
        for ln in report.lines:
            refs = ", ".join(ln.cites)
            out.append(f"- {ln.text}" + (f" [{refs}]" if refs else ""))
        out.append("")
    if report.figures and report.kind != "alert":
        out.append("Figures (fixed rules)")
        out += [f"[{f.id}] {f.text}" for f in report.figures]
        out.append("")
    elif report.figures:
        out += [f"[{f.id}] {f.text}" for f in report.figures] + [""]
    out.append(f"Open: {app_url.rstrip('/')}{report.link}")
    return "\n".join(out).strip() + "\n"


__all__ = ["Alert", "ConnectionDown", "IdentityChanged", "Fig", "Line", "Report", "alert_digest_report", "alert_report", "bulletin_alert",
           "connection_down_alert", "critical_fault_alert", "identity_changed_alert", "incident_figures", "line_daily_report", "mins", "my_work_report",
           "oem_monthly_report", "pct", "plant_weekly_report", "production_figures", "render_text", "rules_calendar",
           "shift_end_report", "spare_alert", "word"]
