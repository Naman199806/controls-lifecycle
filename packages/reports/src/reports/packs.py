"""Report packs (brief 244): the four reports people subscribe to, built for ONE recipient and rendered as text and PDF.

A pack is a plain dict (JSON-able, so the web preview and the sent message are the same document): a period, the
recipient, and sections of figures and rows. Four packs:

* ``line_owner_weekly``  my lines: KPIs against goals, biggest losses, stops left untagged, projects at risk;
* ``department_weekly``  the department's goals, its request queue and its projects at risk;
* ``plant_monthly``      departments side by side, cost of downtime, verified wins;
* ``pilot_weekly``       the pilot-ready checklist per line and the first wins (brief 243).

Rules this module keeps, and tests prove:

* **Scope.** A pack holds only what its recipient can open. The caller hands in data already read as the recipient (row-level
  security and the org chart), and every builder filters it again through a ``Scope`` built from ``can_see`` and ownership.
  ``assert_in_scope`` runs before a pack is returned: a line or person the recipient cannot open raises ``ScopeLeak``
  instead of being sent.
* **The same numbers.** Figures carry the raw value and unit the page holds, written by ``format_metric``, which is the
  python twin of ``apps/web/features/metric-source/format.ts`` (one golden file checks both). Nothing is computed here:
  every value arrives from the rule or store that the page itself reads.
* **No AI.** Deterministic templates only; nothing here says a part is safe to install.

Pure Python: no network, no database. Read-only toward the plant.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Optional, Protocol, Sequence
from xml.sax.saxutils import escape

PACK_FOOTER = ("Built for you from what you can open in Racklore. Facts for discussion; nothing here approves a part or a "
               "change.")
CHANNELS = ("email", "teams", "slack")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_ROWS = 60                                   # rows per section: a pack is a summary, the page has the rest


@dataclass(frozen=True)
class PackDef:
    key: str
    title: str
    audience: str
    cadence: str                                # weekly | monthly
    description: str
    page_key: str                               # the access-matrix row that decides who may subscribe (rules.access)
    default_weekday: int = 0                    # 0 = Monday
    default_month_day: int = 1
    default_hour: int = 7
    needs_department: bool = False


PACKS: dict[str, PackDef] = {p.key: p for p in (
    PackDef("line_owner_weekly", "Line owner weekly", "People who own a line", "weekly",
            "Your lines: KPIs against goals, biggest losses, stops left without a reason, projects at risk.",
            "my-lines"),
    PackDef("department_weekly", "Department weekly", "A department's lead and manager", "weekly",
            "Your department's goals, request queue health and projects at risk.", "department-queue",
            needs_department=True),
    PackDef("plant_monthly", "Plant monthly", "Plant leadership", "monthly",
            "Departments side by side, cost of downtime and verified wins.", "plant"),
    PackDef("pilot_weekly", "Pilot weekly", "Whoever runs a pilot plant", "weekly",
            "Pilot-ready checklist per line and the first verified wins.", "go-live"),
)}


class PackNotAllowed(Exception):
    """The recipient may not open what this pack is about (no department, no access row). ``str(e)`` is shown."""


class ScopeLeak(Exception):
    """A built pack named a line or person its recipient cannot open. It is never sent."""


# ---- numbers: the python twin of metric-source/format.ts ----------------------------------------------------------

NO_DATA = "No data yet"
_COUNT_UNITS = {"min", "stops", "ppm", "faults", "holds", "complaints", "changes", "open items"}
_SMALL_DECIMAL = {"%", "h", "weeks", "units/h", "alarms/h"}


def _round_half_up(x: float) -> float:
    return math.floor(x + 0.5)


def _fixed(value: float, decimals: int) -> str:
    f = 10 ** decimals
    rounded = _round_half_up(_round_half_up(value * f * 1e6) / 1e6) / f
    if rounded == 0:
        rounded = 0.0
    return f"{rounded:,.{decimals}f}"


def _small(v: float) -> str:
    return _fixed(v, 1 if abs(_round_half_up(v * 10) / 10) < 10 else 0)


def format_metric(value: Optional[float], unit: str) -> str:
    """One KPI number, written the way the web writes it (``formatMetric``): % one decimal below 10 and whole above,
    minutes and counts whole, cost whole dollars, $/min cents below 10. ``None`` is "No data yet"."""
    if value is None or isinstance(value, bool) or not math.isfinite(value):
        return NO_DATA
    if unit == "minutes":
        unit = "min"
    if unit == "cost":
        return f"{'-' if value < 0 else ''}${_fixed(abs(value), 0)}"
    if unit == "$/min":
        return f"${_fixed(value, 2) if abs(value) < 10 else _fixed(value, 0)}/min"
    if unit == "%":
        return f"{_small(value)}%"
    if unit == "stops":
        tenths = _round_half_up(value * 10) / 10
        return f"{_fixed(value, 0 if float(tenths).is_integer() else 1)} {'stop' if tenths == 1 else 'stops'}"
    if unit in _COUNT_UNITS:
        return f"{_fixed(value, 0)} {unit}"
    if unit in _SMALL_DECIMAL:
        return f"{_small(value)} {unit}"
    n = f"{_round_half_up(value * 100) / 100:,.2f}".rstrip("0").rstrip(".")
    return f"{n} {unit}" if unit else n


def signed(value: float, unit: str) -> str:
    text = format_metric(abs(value), unit)
    if re.match(r"^\$?0(\.0+)?(%| |$)", text):
        return text
    return f"{'+' if value > 0 else '−'}{text}"


def cell(label: str, value: Optional[float], unit: str, *, kpi: Optional[str] = None, goal: Optional[float] = None,
         status: Optional[str] = None, note: Optional[str] = None, normal: Optional[float] = None,
         line_id: Optional[str] = None) -> dict[str, Any]:
    """One figure. ``status`` is live | partial | no_data; a missing value is always no_data."""
    state = "no_data" if value is None else (status if status in ("live", "partial") else "live")
    out: dict[str, Any] = {"label": label, "kpi": kpi, "value": value, "unit": unit, "display": format_metric(value, unit),
                           "status": state, "goal": goal,
                           "goal_display": None if goal is None else format_metric(goal, unit)}
    if normal is not None:
        out["normal"] = normal
        out["normal_display"] = format_metric(normal, unit)
    if note:
        out["note"] = note
    if line_id is not None:
        out["line_id"] = line_id
    return out


def row(label: str, cells: Sequence[Mapping[str, Any]] = (), *, line_id: Optional[str] = None,
        person_id: Optional[str] = None, href: Optional[str] = None, detail: Optional[str] = None) -> dict[str, Any]:
    out: dict[str, Any] = {"label": label, "cells": [dict(c) for c in cells]}
    if line_id is not None:
        out["line_id"] = str(line_id)
    if person_id is not None:
        out["person_id"] = str(person_id)
    if href:
        out["href"] = href
    if detail:
        out["detail"] = detail
    return out


def section(key: str, title: str, *, cells: Sequence[Mapping[str, Any]] = (), rows: Sequence[Mapping[str, Any]] = (),
            empty: str = "Nothing to report.", note: Optional[str] = None) -> dict[str, Any]:
    shown = list(rows)[:MAX_ROWS]
    return {"key": key, "title": title, "note": note, "cells": [dict(c) for c in cells], "rows": shown,
            "more": max(0, len(rows) - len(shown)), "empty": empty}


# ---- scope: who may open what ---------------------------------------------------------------------------------------

class Org(Protocol):
    """The slice of ``store.org.OrgSnapshot`` (brief 223) a scope reads."""
    def sees_all(self, viewer_user_id: str) -> bool: ...
    def can_see(self, viewer_user_id: str, person_user_id: str) -> bool: ...
    def owned_by(self, user_id: str) -> list[Any]: ...
    def owners_of(self, kind: str, target_id: str) -> list[str]: ...
    def department_of(self, user_id: str) -> Optional[Any]: ...


@dataclass(frozen=True)
class Scope:
    """What the recipient can open. Built from the org chart, never from the pack's own data."""
    viewer_id: str
    department_key: Optional[str] = None
    department_name: Optional[str] = None
    all_lines: bool = False                     # admins, the operations role and plant leadership open every line
    line_ids: frozenset = field(default_factory=frozenset)
    person_ids: frozenset = field(default_factory=frozenset)
    all_people: bool = False

    def line_ok(self, line_id: Any) -> bool:
        return self.all_lines or str(line_id) in self.line_ids

    def person_ok(self, user_id: Any) -> bool:
        return self.all_people or str(user_id) in self.person_ids or str(user_id) == self.viewer_id


def scope_for(org: Org, viewer_id: str, *, lines: Iterable[tuple[str, Sequence[str]]] = (),
              people: Iterable[str] = ()) -> Scope:
    """``lines`` is (line id, ids of the people who own it); ``people`` is every person the pack could name.

    A line opens for you when you own it, when someone you can see owns it, or when you see everything (admins, the
    operations role, plant leadership). A person opens by ``can_see``: you, and everyone under you."""
    v = str(viewer_id)
    dept = org.department_of(v)
    everything = org.sees_all(v) or (dept is not None and getattr(dept, "key", None) == "plant_leadership")
    mine = {str(o.target_id) for o in org.owned_by(v) if o.kind == "line"}
    open_lines = set(mine)
    for line_id, owners in lines:
        if str(line_id) in mine or any(org.can_see(v, o) for o in owners):
            open_lines.add(str(line_id))
    open_people = {str(p) for p in people if org.can_see(v, str(p))} | {v}
    return Scope(viewer_id=v, department_key=getattr(dept, "key", None), department_name=getattr(dept, "name", None),
                 all_lines=everything, line_ids=frozenset(open_lines), person_ids=frozenset(open_people),
                 all_people=org.sees_all(v))


def pack_ids(pack: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    """Every line id and person id a built pack names (rows and cells)."""
    lines: set[str] = set()
    people: set[str] = set()
    for sec in pack["sections"]:
        for c in sec.get("cells", ()):
            if c.get("line_id"):
                lines.add(str(c["line_id"]))
        for r in sec.get("rows", ()):
            if r.get("line_id"):
                lines.add(str(r["line_id"]))
            if r.get("person_id"):
                people.add(str(r["person_id"]))
            for c in r.get("cells", ()):
                if c.get("line_id"):
                    lines.add(str(c["line_id"]))
    return lines, people


def assert_in_scope(pack: Mapping[str, Any], scope: Scope) -> None:
    lines, people = pack_ids(pack)
    bad_l = sorted(x for x in lines if not scope.line_ok(x))
    bad_p = sorted(x for x in people if not scope.person_ok(x))
    if bad_l or bad_p:
        raise ScopeLeak(f"pack names {len(bad_l)} line(s) and {len(bad_p)} person(s) the recipient cannot open")


# ---- periods ------------------------------------------------------------------------------------------------------

def period_for(pack_key: str, send_day: date) -> dict[str, str]:
    """The window a pack covers, from the local day it goes out. Weekly: the 7 days before. Monthly: the month before."""
    d = PACKS[pack_key]
    if d.cadence == "monthly":
        last = send_day.replace(day=1) - timedelta(days=1)
        first = last.replace(day=1)
        return {"key": f"{first.year}-{first.month:02d}", "label": first.strftime("%B %Y"), "start": first.isoformat(),
                "end": last.isoformat()}
    end = send_day - timedelta(days=1)
    start = end - timedelta(days=6)
    y, w, _ = start.isocalendar()
    return {"key": f"{y}-W{w:02d}", "label": f"{start.strftime('%b')} {start.day} to {end.strftime('%b')} {end.day}",
            "start": start.isoformat(), "end": end.isoformat()}


# ---- builders -----------------------------------------------------------------------------------------------------

def _line_href(line_id: str) -> str:
    return f"/lines/{line_id}"


def _line_owner(cards: Sequence[Mapping[str, Any]], scope: Scope) -> list[dict[str, Any]]:
    mine = [c for c in cards if scope.line_ok(c["line_id"])]
    kpis, losses, stops, projects = [], [], [], []
    for c in mine:
        lid, name = str(c["line_id"]), c["name"]
        owner = c.get("owner")
        who = owner["name"] if owner and scope.person_ok(owner["user_id"]) else None
        pid = owner["user_id"] if owner and scope.person_ok(owner["user_id"]) else None
        if not c.get("has_data"):
            kpis.append(row(name, line_id=lid, href=_line_href(lid), detail=(c.get("connect") or {}).get("message")
                            or "No data yet.", person_id=pid))
            stops.append(row(name, [cell("Stops waiting", c.get("stops_waiting") or 0, "stops")], line_id=lid))
            continue
        oee, down = c.get("oee") or {}, c.get("downtime") or {}
        kpis.append(row(name, [
            cell("OEE", oee.get("value"), "%", kpi="oee", goal=oee.get("goal")),
            cell("Downtime this week", down.get("week"), "min", kpi="downtime_minutes", normal=down.get("week_normal")),
        ], line_id=lid, person_id=pid, href=_line_href(lid), detail=None if who is None else f"Owner: {who}"))
        loss = c.get("biggest_loss")
        losses.append(row(name, [cell(loss["label"], loss["minutes"], "min")] if loss else [], line_id=lid,
                          href=_line_href(lid), detail=None if loss else "No stops this week."))
        stops.append(row(name, [cell("Stops waiting for a reason", c.get("stops_waiting") or 0, "stops")], line_id=lid,
                         href="/work-orders/stops"))
        for p in (c.get("projects_at_risk") or {}).get("items", ()):
            projects.append(row(p["title"], line_id=lid, href=p.get("href"), detail=f"{name}: {p['detail']}"))
    stops.sort(key=lambda r: -(r["cells"][0]["value"] or 0))
    late = sum((c.get("overdue_tickets") or {}).get("count", 0) for c in mine)
    return [
        section("kpis", "KPIs against goals", rows=kpis, empty="You own no line yet."),
        section("losses", "Biggest loss per line", rows=losses, empty="No stops this week."),
        section("untagged", "Stops left without a reason", rows=[r for r in stops if r["cells"][0]["value"]],
                empty="Every stop has a reason."),
        section("projects", "Projects at risk", rows=projects,
                cells=[cell("Overdue tickets on your lines", late, "")] if mine else [], empty="No project is at risk."),
    ]


def _department(data: Mapping[str, Any], scope: Scope) -> list[dict[str, Any]]:
    dept = data.get("department") or {}
    goals = []
    for g in data.get("goals", ()):
        owner = g.get("person_id")
        if owner is not None and not scope.person_ok(owner):
            continue                                           # someone else's personal goal is not in your pack
        goals.append(row(g["title"], [cell("Now", g.get("value"), g.get("unit", ""), kpi=g.get("kpi"), goal=g.get("target"),
                                           status=g.get("data_status"))],
                         person_id=owner, href=g.get("href"), detail=str(g.get("status", "")).replace("_", " ") or None))
    q = data.get("queue") or {}
    queue = [cell("Opened", q.get("opened"), ""), cell("Closed", q.get("closed"), ""), cell("Open now", q.get("open"), ""),
             cell("Past their due date", q.get("breached"), "")]
    risky = [row(p["title"], line_id=p.get("line_id"), href=p.get("href"), detail=p.get("detail"))
             for p in data.get("projects_at_risk", ()) if p.get("line_id") is None or scope.line_ok(p["line_id"])]
    return [
        section("goals", f"{dept.get('name', 'Department')} goals", rows=goals, empty="No goal is set for this period."),
        section("queue", "Request queue health", cells=queue if q else [], empty="No requests this week.",
                note=None if not q else f"Tickets of the {dept.get('name', 'department')} queue, this period."),
        section("projects", "Projects at risk", rows=risky, empty="No project is at risk."),
    ]


def _plant(data: Mapping[str, Any], scope: Scope) -> list[dict[str, Any]]:
    plant = data.get("plant") or {}
    depts = []
    for d in data.get("departments", ()):
        cells = [cell(k.get("label", k["kpi"]), k.get("value"), k.get("unit", ""), kpi=k["kpi"], status=k.get("status"),
                      goal=k.get("goal")) for k in d.get("kpis", ())]
        q = d.get("queue") or {}
        cells += [cell("Opened", q.get("opened"), ""), cell("Closed", q.get("closed"), ""),
                  cell("Open now", q.get("open"), ""), cell("Past their due date", q.get("breached"), "")] if q else []
        depts.append(row(d["name"], cells))
    wins = [row(w["title"], [cell("Recovered per day", w.get("minutes_per_day"), "min")] if w.get("minutes_per_day") is not None
                else [], line_id=w.get("line_id"), href=w.get("href"), detail=w.get("detail"))
            for w in data.get("wins", ()) if w.get("line_id") is None or scope.line_ok(w["line_id"])]
    top = [cell(k.get("label", k["kpi"]), k.get("value"), k.get("unit", ""), kpi=k["kpi"], status=k.get("status"),
                goal=k.get("goal")) for k in data.get("plant_kpis", ())]
    cost = data.get("cost_of_downtime") or {}
    return [
        section("plant", plant.get("name", "Plant"), cells=top, empty="No plant figures yet."),
        section("departments", "Departments side by side", rows=depts, empty="No department has figures yet."),
        section("cost", "Cost of downtime",
                cells=[cell("Cost of downtime", cost.get("value"), "cost", kpi="cost_of_downtime", status=cost.get("status"),
                            note=cost.get("note"))]),
        section("wins", "Verified wins", rows=wins, empty="No verified win this month."),
    ]


def _pilot(data: Mapping[str, Any], scope: Scope) -> list[dict[str, Any]]:
    check, wins = [], []
    for ln in data.get("lines", ()):
        if not scope.line_ok(ln["line_id"]):
            continue
        lid = str(ln["line_id"])
        days = ln.get("days_since_first_data")
        check.append(row(ln["name"], [cell("Checklist passed", ln["passed"], ""), cell("of", ln["total"], "")],
                         line_id=lid, href=f"/lines/{lid}/pilot-ready",
                         detail=f"{ln['status'].replace('_', ' ')}" + ("" if days is None else f", {days} days since first data")))
        for it in ln.get("items", ()):
            if not it["passed"]:
                check.append(row(f"{ln['name']}: {it['title']}", line_id=lid, detail=f"{it['number']}. {it.get('fix') or ''}".strip()))
        if ln.get("first_win"):
            wins.append(row(ln["first_win"], line_id=lid, detail=f"{ln['name']}, confirmed {ln.get('first_win_at') or ''}".strip(", ")))
    return [section("checklist", "Pilot-ready checklist", rows=check, empty="No pilot line yet."),
            section("wins", "First wins", rows=wins, empty="No verified win yet.")]


_BUILDERS = {"line_owner_weekly": _line_owner, "department_weekly": _department, "plant_monthly": _plant,
             "pilot_weekly": _pilot}


def build_pack(key: str, data: Any, *, scope: Scope, recipient: Mapping[str, Any], period: Mapping[str, str],
               now: datetime) -> dict[str, Any]:
    """The pack for ``recipient``. ``data`` is what the page reads, already read as that person. Raises ``PackNotAllowed``
    when the pack needs a department the recipient does not have, and ``ScopeLeak`` if anything out of scope got through."""
    d = PACKS.get(key)
    if d is None:
        raise PackNotAllowed(f"There is no report called {key}.")
    if d.needs_department and scope.department_key is None:
        raise PackNotAllowed("This report is for people with a department in the org chart.")
    sections = _BUILDERS[key](data, scope)
    pack = {"key": key, "title": d.title, "cadence": d.cadence, "period": dict(period),
            "recipient": {"user_id": str(recipient.get("user_id", scope.viewer_id)), "name": recipient.get("name") or "",
                          "department": scope.department_name},
            "sections": sections, "footer": PACK_FOOTER, "as_of": now.isoformat()}
    assert_in_scope(pack, scope)
    return pack


def pack_subject(pack: Mapping[str, Any]) -> str:
    return f"{pack['title']}: {pack['period']['label']}"


def pack_stem(pack: Mapping[str, Any]) -> str:
    return f"{pack['key'].replace('_', '-')}-{pack['period']['key']}"


# ---- text and PDF ---------------------------------------------------------------------------------------------------

def _cell_text(c: Mapping[str, Any]) -> str:
    out = f"{c['label']}: {c['display']}"
    if c.get("goal_display"):
        out += f" (goal {c['goal_display']})"
    if c.get("normal_display"):
        out += f" (normal {c['normal_display']})"
    if c.get("status") == "partial":
        out += " [partial data]"
    return out


def render_text(pack: Mapping[str, Any], app_url: str = "") -> str:
    """Plain text: the email body, and the Teams and Slack message. Same figures as the PDF."""
    out = [f"{pack['title']} · {pack['period']['label']}"]
    if pack["recipient"].get("name"):
        out.append(f"For {pack['recipient']['name']}")
    for sec in pack["sections"]:
        out += ["", sec["title"].upper()]
        if sec.get("note"):
            out.append(sec["note"])
        out += [f"  {_cell_text(c)}" for c in sec["cells"]]
        for r in sec["rows"]:
            parts = "; ".join(_cell_text(c) for c in r["cells"])
            line = f"  - {r['label']}" + (f": {parts}" if parts else "")
            out.append(line + (f" ({r['detail']})" if r.get("detail") else ""))
        if sec.get("more"):
            out.append(f"  and {sec['more']} more on the page")
        if not sec["cells"] and not sec["rows"]:
            out.append(f"  {sec['empty']}")
    out += ["", pack["footer"]]
    if app_url:
        out.append(f"Open Racklore: {app_url.rstrip('/')}/reports/schedules")
    return "\n".join(out)


INK, MUTED, LINE = "#121820", "#556171", "#DDE1E7"          # apps/web/app/globals.css


def render_pdf(pack: Mapping[str, Any], *, compress: bool = True) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ink, muted = colors.HexColor(INK), colors.HexColor(MUTED)
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=ink)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=ink, spaceBefore=10, spaceAfter=3)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9, leading=12, textColor=ink)
    small = ParagraphStyle("small", parent=body, fontSize=8, leading=10.5, textColor=muted)
    margin = 16 * mm
    width = LETTER[0] - 2 * margin

    def p(text: str, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(str(text)), style)

    story: list[Any] = [p(pack["title"], h1), p(f"{pack['period']['label']} ({pack['period']['start']} to "
                                                f"{pack['period']['end']})"
                                                + (f" · for {pack['recipient']['name']}" if pack["recipient"].get("name") else ""),
                                                small)]
    for sec in pack["sections"]:
        block: list[Any] = [p(sec["title"], h2)]
        if sec.get("note"):
            block.append(p(sec["note"], small))
        rows = [[p(c["label"]), p(_cell_text(c).split(": ", 1)[1])] for c in sec["cells"]]
        for r in sec["rows"]:
            figs = "; ".join(_cell_text(c) for c in r["cells"])
            rows.append([p(r["label"]), p(" ".join(x for x in (figs, f"({r['detail']})" if r.get("detail") else "") if x), body)])
        if rows:
            t = Table(rows, colWidths=[width * 0.34, width * 0.66], repeatRows=0)
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
            block.append(t)
        else:
            block.append(p(sec["empty"], small))
        if sec.get("more"):
            block.append(p(f"and {sec['more']} more on the page", small))
        story.append(KeepTogether(block[:3]))
        story.extend(block[3:])
    story.append(Spacer(1, 8))

    def footer(canvas: Any, _doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(muted)
        canvas.drawString(margin, 9 * mm, pack["footer"][:150])
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=18 * mm,
                      title=pack_subject(pack), author="Racklore", pageCompression=1 if compress else 0,
                      invariant=1).build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


__all__ = ["CHANNELS", "NO_DATA", "PACKS", "PACK_FOOTER", "PackDef", "PackNotAllowed", "Scope", "ScopeLeak", "WEEKDAYS",
           "assert_in_scope", "build_pack", "cell", "format_metric", "pack_ids", "pack_stem", "pack_subject", "period_for",
           "render_pdf", "render_text", "row", "scope_for", "section", "signed"]
