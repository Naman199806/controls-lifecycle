"""Read-only tools for the line assistant, over one line's snapshot (``LineContext``).

Tools, not free chat: every number the assistant may state comes out of one of these. KPIs and the loss
Pareto are computed by ``rules.kpi``; process flags were decided by ``rules.spc`` (each carries its cited
rule); payback figures are ``rules.payback`` results stored with each proposal; fault codes and manual
passages come from brief 73's troubleshooting tools (``LineContext.machine_tools``). Every record carries a
``source_id`` the answer must cite. When a section has no data the result says which import would fill it.
Nothing here decides compatibility or writes anywhere.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Optional
from urllib.parse import quote

from rules import downtime
from rules.kpi import KPI_SOURCE, Period, Stop, line_report
from rules.payback import PAYBACK_SOURCE
from rules.signals import parts_not_read

from ai.core.llm import ToolSpec
from ai.features.line_assistant.context import Citation, LineContext, MachineRef

DEFAULT_DAYS = 7
MAX_DAYS = 92
MAX_EVENTS = 30
MAX_FLAGS = 20
MAX_ORDERS = 10
MAX_ALARMS = 20
MAX_PARTS = 30
MAX_PROPOSALS = 10

# Which import answers a question when its section is empty. Shown to the person as is.
MISSING: dict[str, tuple[str, str]] = {
    "kpis": ("Production counts", "Import an MES production-count export (Import → MES / KPIs) to get OEE."),
    "downtime": ("Downtime events", "Import an MES downtime log (Import → MES / KPIs) to get stops and reasons."),
    "process": ("Process data", "Import a historian or PLC-log CSV on the machine's Process tab to get drift flags."),
    "work_orders": ("Work orders", "Import a CMMS work-order export (Work orders → Import) to get repair history."),
    "spares": ("Spares and lifecycle", "Import the machine's controller project and the storeroom list (Spares) "
                                       "to get lifecycle status and shelf counts."),
    "proposals": ("Improvement proposals", "Generate proposals on the line's Improvements page to get options "
                                          "with payback."),
    "robot_alarms": ("Robot alarms", "Upload the robot's alarm-history export on the machine page to get alarms."),
    "faults": ("Fault codes and manuals", "Upload the machine's manual on its Troubleshoot tab so its fault table "
                                         "and pages can be searched."),
}

_OPEN = ("draft", "accepted")
_FLAGGED = ("drifting", "out_of_spec")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ToolInputError(ValueError):
    pass


# ---- small helpers ------------------------------------------------------------------------

def _utc(d: datetime) -> datetime:
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def _iso(d: Optional[datetime]) -> Optional[str]:
    return _utc(d).strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


def _parse_when(v: Any, name: str) -> tuple[datetime, bool]:
    """ISO date or date-time -> (UTC datetime, was a bare date)."""
    if not isinstance(v, str) or not v.strip():
        raise ToolInputError(f"{name} must be an ISO 8601 date or date-time")
    s = v.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return datetime.combine(date.fromisoformat(s), time(), tzinfo=timezone.utc), True
        return _utc(datetime.fromisoformat(s.replace("Z", "+00:00"))), False
    except ValueError:
        raise ToolInputError(f"{name} must be an ISO 8601 date or date-time, not {v!r}") from None


def window(ctx: LineContext, start: Any = None, end: Any = None, days: Any = None) -> tuple[datetime, datetime]:
    """[start, end) in UTC. A bare start date with no end means that one day; default the last 7 days."""
    if days is not None and (not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= MAX_DAYS):
        raise ToolInputError(f"days must be a whole number from 1 to {MAX_DAYS}")
    e = _parse_when(end, "end")[0] if end not in (None, "") else None
    if start not in (None, ""):
        s, bare = _parse_when(start, "start")
        if e is None:
            e = s + timedelta(days=days or 1) if bare or days else min(_utc(ctx.now), s + timedelta(days=DEFAULT_DAYS))
    else:
        e = e or _utc(ctx.now)
        s = e - timedelta(days=days or DEFAULT_DAYS)
    if e <= s:
        raise ToolInputError("the window end must be after its start")
    if e - s > timedelta(days=MAX_DAYS):
        raise ToolInputError(f"a window is at most {MAX_DAYS} days")
    return s, e


def _pct(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(x * 100, 1)


def resolve_machine(ctx: LineContext, ref: Any) -> Optional[MachineRef]:
    """A machine of this line by id or name (exact, then unique partial match, case ignored)."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    want = ref.strip().casefold()
    for m in ctx.machines:
        if m.id.casefold() == want or m.name.casefold() == want:
            return m
    hits = [m for m in ctx.machines if want in m.name.casefold() or m.name.casefold() in want]
    return hits[0] if len(hits) == 1 else None


def _unknown_machine(ctx: LineContext, ref: str) -> dict[str, Any]:
    return {"found": False, "note": f"not in the data: no machine {ref!r} on {ctx.line_name}",
            "machines": [m.name for m in ctx.machines]}


def missing(section: str) -> dict[str, Any]:
    label, hint = MISSING[section]
    return {"section": section, "label": label, "import": hint}


def _hrefs(ctx: LineContext) -> dict[str, str]:
    lid = quote(ctx.line_id, safe="")
    return {"kpis": f"/lines/{lid}/kpis", "proposals": f"/lines/{lid}/proposals"}


def _machine_href(machine_id: Optional[str], tab: str = "") -> Optional[str]:
    if not machine_id:
        return None
    return f"/machines/{quote(machine_id, safe='')}" + (f"/{tab}" if tab else "")


def _kpi_href(ctx: LineContext, s: datetime, e: datetime) -> str:
    days = max(1, round((e - s).total_seconds() / 86400))
    return f"{_hrefs(ctx)['kpis']}?days={days}&end={quote(_iso(e) or '', safe='')}"


class _Out:
    """Collects the citations a tool result carries."""

    def __init__(self) -> None:
        self.cites: dict[str, Citation] = {}

    def cite(self, c: Citation) -> str:
        self.cites.setdefault(c.id, c)
        return c.id


# ---- tools --------------------------------------------------------------------------------

def _periods(ctx: LineContext) -> list[Period]:
    return [Period(ctx.line_id, r.machine_id, r.shift, _utc(r.start), _utc(r.end), r.good, r.scrap,
                   r.ideal_cycle_seconds, r.id) for r in ctx.runs]


def _stops(ctx: LineContext) -> list[Stop]:
    return [Stop(ctx.line_id, e.machine_id, _utc(e.start), _utc(e.end), e.planned, e.reason_code, e.reason_text, e.id)
            for e in ctx.events]


def _lost(ctx: LineContext, start: datetime, end: datetime) -> Optional[list[Stop]]:
    """The window's downtime stops from the one source ``rules.downtime`` picks; None without the records."""
    if ctx.records is None:
        return None
    return [Stop(ctx.line_id, x.machine_id, x.started_at, x.ended_at, False, x.reason_code, x.reason_text, x.id)
            for x in downtime.choose(ctx.records, start, end).records]


def _oee_dict(o: Any) -> dict[str, Any]:
    i = o.inputs
    return {"oee_pct": _pct(o.oee), "availability_pct": _pct(o.availability), "performance_pct": _pct(o.performance),
            "quality_pct": _pct(o.quality), "planned_production_minutes": i.planned_production_minutes,
            "unplanned_downtime_minutes": i.unplanned_downtime_minutes, "good_count": i.good_count,
            "scrap_count": i.scrap_count, "total_count": i.total_count}


def line_kpis(ctx: LineContext, out: _Out, start: Any = None, end: Any = None, days: Any = None) -> dict[str, Any]:
    """OEE (with A x P x Q) for a window and the same length just before it, per day and shift, and the
    top (machine, reason) losses. Computed by rules.kpi."""
    s, e = window(ctx, start, end, days)
    if not ctx.runs and not ctx.events:
        return {"found": False, "missing": [missing("kpis"), missing("downtime")]}
    rep = line_report(_periods(ctx), _stops(ctx), start=s, end=e, line_id=ctx.line_id,
                      downtime_stops=_lost(ctx, s, e))
    sid = out.cite(Citation(f"kpi:{_iso(s)}/{_iso(e)}", "kpi", f"{ctx.line_name} KPIs {s.date()} to "
                            f"{(e - timedelta(seconds=1)).date()}", _kpi_href(ctx, s, e)))
    psid = out.cite(Citation(f"kpi:{_iso(rep.previous_window.start)}/{_iso(s)}", "kpi",
                             f"{ctx.line_name} KPIs {rep.previous_window.start.date()} to "
                             f"{(s - timedelta(seconds=1)).date()}", _kpi_href(ctx, rep.previous_window.start, s)))
    by_day = []
    for o in rep.trend:
        d0 = datetime.combine(date.fromisoformat(o.key), time(), tzinfo=timezone.utc)
        did = out.cite(Citation(f"kpi:{_iso(d0)}/{_iso(d0 + timedelta(days=1))}", "kpi",
                                f"{ctx.line_name} KPIs {o.key}", _kpi_href(ctx, d0, d0 + timedelta(days=1))))
        by_day.append({"source_id": did, "day": o.key, "weekday": _WEEKDAYS[d0.weekday()], **_oee_dict(o)})
    losses = []
    for p in rep.top_losses:
        name = ctx.machine_name(p.machine_id) or "Line"
        label = f"{name} · {p.reason_code or ''}{' · ' if p.reason_code and p.reason_text else ''}{p.reason_text or ''}"
        lid = out.cite(Citation(f"loss:{_iso(s)}/{_iso(e)}:{p.key}", "loss", f"Loss {label} ({s.date()} to "
                                f"{(e - timedelta(seconds=1)).date()})", _kpi_href(ctx, s, e)))
        losses.append({"source_id": lid, "machine": name, "machine_id": p.machine_id, "reason_code": p.reason_code,
                       "reason_text": p.reason_text, "minutes": p.minutes, "stops": p.events,
                       "share_pct": _pct(p.share)})
    result: dict[str, Any] = {
        "found": True, "window": {"start": _iso(s), "end": _iso(e)},
        "current": {"source_id": sid, **_oee_dict(rep.current), "formula": rep.current.formula,
                    "parts_not_read": parts_not_read(ctx.unread, [(s, e)])},        # not in good_count, nor in OEE
        "previous": {"source_id": psid, **_oee_dict(rep.previous),
                     "parts_not_read": parts_not_read(ctx.unread, [(rep.previous_window.start, s)])},
        "change_points": {"oee": rep.change.oee_points, "availability": rep.change.availability_points,
                          "performance": rep.change.performance_points, "quality": rep.change.quality_points,
                          "direction": rep.change.direction},
        "by_day": by_day,
        "by_shift": [{"source_id": sid, "shift": o.key, **_oee_dict(o)} for o in rep.by_shift],
        "top_losses": losses, "planned_downtime_minutes": rep.planned_downtime_minutes,
        "warnings": list(rep.current.warnings), "source": KPI_SOURCE,
    }
    if not ctx.runs:
        result["missing"] = [missing("kpis")]
    if not ctx.events:
        result["missing"] = [*result.get("missing", []), missing("downtime")]
    return result


def _minutes(a: datetime, b: datetime) -> float:
    return round((b - a).total_seconds() / 60, 1)


def downtime_events(ctx: LineContext, out: _Out, start: Any = None, end: Any = None, machine: Any = None,
                    reason: Any = None) -> dict[str, Any]:
    """Stops in a window with their reasons, longest first."""
    s, e = window(ctx, start, end)
    if not ctx.events:
        return {"found": False, "missing": [missing("downtime")]}
    m = None
    if machine not in (None, ""):
        m = resolve_machine(ctx, machine)
        if m is None:
            return _unknown_machine(ctx, str(machine))
    want = str(reason or "").strip().casefold()
    got = []
    for ev in ctx.events:
        a, b = max(_utc(ev.start), s), min(_utc(ev.end), e)
        if b <= a or (m and ev.machine_id != m.id):
            continue
        if want and want not in (ev.reason_code or "").casefold() and want not in (ev.reason_text or "").casefold():
            continue
        got.append((ev, _minutes(a, b)))
    got.sort(key=lambda t: (-t[1], _utc(t[0].start)))
    rows = []
    for ev, mins in got[:MAX_EVENTS]:
        name = ctx.machine_name(ev.machine_id) or "Line"
        sid = out.cite(Citation(f"event:{ev.id}", "event", f"Stop {name} {_iso(ev.start)} "
                                f"({ev.reason_code or ev.reason_text or 'no reason'})"
                                + (f", {ev.source_ref}" if ev.source_ref else ""), _kpi_href(ctx, s, e)))
        rows.append({"source_id": sid, "machine": name, "start": _iso(ev.start), "end": _iso(ev.end),
                     "minutes": mins, "planned": ev.planned, "reason_code": ev.reason_code,
                     "reason_text": ev.reason_text})
    unplanned = [x for x in got if not x[0].planned]
    count, minutes = len(unplanned), round(sum(x[1] for x in unplanned), 1)
    source = None
    lost = _lost(ctx, s, e)
    if lost is not None and not want:       # the totals every screen shows for this window
        mine = [x for x in lost if not m or x.machine_id == m.id]
        count = len(mine)
        minutes = round(sum(_minutes(max(x.start, s), min(x.end, e)) for x in mine), 1)
        source = downtime.source_words([downtime.choose(ctx.records, s, e).source])
    what = " ".join(x for x in ((m.name if m else ctx.line_name), str(reason or "").strip()) if x)
    qid = out.cite(Citation(f"events:{_iso(s)}/{_iso(e)}:{m.id if m else ''}:{want}", "events",
                            f"Stops {what} {s.date()} to {(e - timedelta(seconds=1)).date()}", _kpi_href(ctx, s, e)))
    return {"found": True, "source_id": qid, "window": {"start": _iso(s), "end": _iso(e)}, "count": len(got),
            "unplanned_count": count, "unplanned_minutes": minutes, "downtime_source": source,
            "events": rows, "shown": len(rows)}


def process_flags(ctx: LineContext, out: _Out, machine: Any = None) -> dict[str, Any]:
    """Parameters that are drifting or out of spec and their SPC flags, each citing its rule (rules.spc)."""
    m = None
    if machine not in (None, ""):
        m = resolve_machine(ctx, machine)
        if m is None:
            return _unknown_machine(ctx, str(machine))
    params = [p for p in ctx.params if m is None or p.machine_id == m.id]
    if not params:
        return {"found": False, "missing": [missing("process")]}
    flagged = []
    for p in params:
        if p.status not in _FLAGGED:
            continue
        sid = out.cite(Citation(f"param:{p.id}", "param", f"{ctx.machine_name(p.machine_id)} · {p.name}: "
                                f"{p.status.replace('_', ' ')}", _machine_href(p.machine_id, "process")))
        flagged.append({"source_id": sid, "machine": ctx.machine_name(p.machine_id), "parameter": p.name,
                        "unit": p.unit, "status": p.status, "cpk": p.cpk, "flag_count": p.flag_count,
                        "last_value": p.last_value, "lsl": p.lsl, "usl": p.usl})
    ids = {p.id for p in params}
    flags = sorted((f for f in ctx.flags if f.parameter_id in ids), key=lambda f: _utc(f.start), reverse=True)
    rows = []
    for f in flags[:MAX_FLAGS]:
        sid = out.cite(Citation(f"flag:{f.id}", "flag", f"{f.parameter_name}: {f.title} ({_iso(f.start)})",
                                _machine_href(f.machine_id, "process")))
        rows.append({"source_id": sid, "machine": ctx.machine_name(f.machine_id), "parameter": f.parameter_name,
                     "unit": f.unit, "kind": f.kind, "rule": f.rule_id, "title": f.title, "start": _iso(f.start),
                     "end": _iso(f.end), "peak": f.peak, "limit": f.limit_value, "rule_source": f.citation})
    return {"found": True, "parameters_checked": len(params), "flagged_parameters": flagged, "flags": rows,
            "note": "Flags are decided by fixed SPC rules (rules.spc); each cites its rule."}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9\-]*", (text or "").lower()) if len(w) >= 3}


def work_orders(ctx: LineContext, out: _Out, machine: Any = None, query: Any = None) -> dict[str, Any]:
    """Past work orders on the line's machines (same failure code or words first, newest first)."""
    m = None
    if machine not in (None, ""):
        m = resolve_machine(ctx, machine)
        if m is None:
            return _unknown_machine(ctx, str(machine))
    pool = [w for w in ctx.work_orders if m is None or w.machine_id == m.id]
    if not pool:
        return {"found": False, "missing": [missing("work_orders")]}
    want = _words(str(query or ""))
    scored = []
    for w in pool:
        have = _words(" ".join(x for x in (w.description, w.failure_code, w.part_ref, w.type) if x))
        sc = len(want & have) + (5 if w.failure_code and w.failure_code.lower() in want else 0)
        if want and not sc:
            continue
        scored.append((sc, _iso(w.opened_at) or "", w))
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    rows = []
    for _, _, w in scored[:MAX_ORDERS]:
        name = ctx.machine_name(w.machine_id)
        when = f" ({w.opened_at.date()})" if w.opened_at else ""
        sid = out.cite(Citation(f"wo:{w.id}", "work_order", f"Work order {w.id}{when}, {name}",
                                _machine_href(w.machine_id)))
        rows.append({"source_id": sid, "id": w.id, "machine": name, "opened_at": _iso(w.opened_at),
                     "closed_at": _iso(w.closed_at), "description": w.description, "failure_code": w.failure_code,
                     "downtime_minutes": w.downtime_minutes, "type": w.type, "part_ref": w.part_ref})
    if not rows:
        return {"found": False, "count": 0, "work_orders": [], "note": "no matching work orders on file"}
    return {"found": True, "count": len(rows), "work_orders": rows}


def spares_and_risk(ctx: LineContext, out: _Out, machine: Any = None) -> dict[str, Any]:
    """Key parts with lifecycle status (from cited lifecycle records) and spares on the shelf, plus each
    machine's saved risk score. Never says a part is compatible: that is a rule verdict (Spares page)."""
    m = None
    if machine not in (None, ""):
        m = resolve_machine(ctx, machine)
        if m is None:
            return _unknown_machine(ctx, str(machine))
    machines = [m] if m else list(ctx.machines)
    parts = [p for p in ctx.parts if any(p.machine_id == x.id for x in machines)]
    if not parts:
        return {"found": False, "missing": [missing("spares")]}
    risk = []
    for x in machines:
        if x.risk_score is not None:
            sid = out.cite(Citation(f"risk:{x.id}", "risk", f"Risk score {x.name}", _machine_href(x.id)))
            risk.append({"source_id": sid, "machine": x.name, "risk_score": x.risk_score})
    order = {"discontinued": 0, "end_of_life": 1, "active_mature": 2, "unknown": 3, "active": 4}
    parts.sort(key=lambda p: (order.get(p.lifecycle_status, 3), p.qty_on_shelf if p.qty_on_shelf is not None else -1))
    rows = []
    for p in parts[:MAX_PARTS]:
        sid = out.cite(Citation(f"part:{p.machine_id}:{p.catalog_number}", "part",
                                f"Part {p.catalog_number} on {ctx.machine_name(p.machine_id)}",
                                _machine_href(p.machine_id)))
        rows.append({"source_id": sid, "machine": ctx.machine_name(p.machine_id), "catalog_number": p.catalog_number,
                     "description": p.description, "manufacturer": p.manufacturer,
                     "lifecycle_status": p.lifecycle_status, "lifecycle_source": p.lifecycle_source_url,
                     "qty_on_shelf": p.qty_on_shelf})
    return {"found": True, "risk": sorted(risk, key=lambda r: -r["risk_score"]), "parts": rows,
            "note": "Lifecycle and shelf counts are data. Whether a replacement fits is a rule verdict on the "
                    "Spares page, not something this assistant says."}


def _money_view(pb: dict[str, Any]) -> dict[str, Any]:
    keep = ("one_time_cost", "weekly_benefit", "annual_benefit", "payback_months", "net_3yr",
            "recovered_minutes_per_week", "is_estimate", "warnings", "calculator_version")
    return {k: pb.get(k) for k in keep if k in pb}


def open_proposals(ctx: LineContext, out: _Out) -> dict[str, Any]:
    """Open improvement proposals (draft or accepted) with payback computed by rules.payback, best first."""
    if not ctx.proposals:
        return {"found": False, "missing": [missing("proposals")]}
    open_ = [p for p in ctx.proposals if p.status in _OPEN]

    def best(p):
        pm = (p.payback or {}).get("payback_months") or {}
        low = pm.get("low") if isinstance(pm, dict) else None
        return (low is None, low if low is not None else 0, p.title)

    rows = []
    for p in sorted(open_, key=best)[:MAX_PROPOSALS]:
        sid = out.cite(Citation(f"proposal:{p.id}", "proposal", f"Proposal: {p.title}",
                                f"{_hrefs(ctx)['proposals']}#{quote(p.id, safe='')}"))
        rows.append({"source_id": sid, "title": p.title, "category": p.category, "horizon": p.horizon,
                     "status": p.status, "machine": ctx.machine_name(p.machine_id), "loss": p.loss_label,
                     "payback": _money_view(p.payback or {})})
    return {"found": True, "count": len(rows), "proposals": rows, "source": PAYBACK_SOURCE,
            "note": "Money is computed by the payback calculator from inputs a person can edit; estimates."}


def robot_alarms(ctx: LineContext, out: _Out, machine: Any = None, start: Any = None, end: Any = None) -> dict[str, Any]:
    """Robot alarms from uploaded alarm-history exports, newest first."""
    m = None
    if machine not in (None, ""):
        m = resolve_machine(ctx, machine)
        if m is None:
            return _unknown_machine(ctx, str(machine))
    pool = [a for a in ctx.alarms if m is None or a.machine_id == m.id]
    if not pool:
        return {"found": False, "missing": [missing("robot_alarms")]}
    s = e = None
    if start not in (None, "") or end not in (None, ""):
        s, e = window(ctx, start, end)
    rows = []
    for a in sorted(pool, key=lambda a: a.occurred_at, reverse=True):
        try:
            at = _parse_when(a.occurred_at, "occurred_at")[0]
        except ToolInputError:
            at = None
        if s is not None and (at is None or not s <= at < e):
            continue
        sid = out.cite(Citation(f"alarm:{a.machine_id}:{a.code}:{a.occurred_at}", "alarm",
                                f"Robot alarm {a.code} {a.occurred_at}, {ctx.machine_name(a.machine_id)}",
                                _machine_href(a.machine_id)))
        rows.append({"source_id": sid, "machine": ctx.machine_name(a.machine_id), "code": a.code, "text": a.text,
                     "occurred_at": a.occurred_at, "severity": a.severity})
        if len(rows) >= MAX_ALARMS:
            break
    return {"found": bool(rows), "count": len(rows), "alarms": rows}


def machine_troubleshoot(ctx: LineContext, out: _Out, machine: Any = None, fault_code: Any = None,
                         query: Any = None) -> dict[str, Any]:
    """Brief 73's troubleshooting tools for one machine: the fault table entry, manual passages and what
    fixed it before."""
    m = resolve_machine(ctx, machine)
    if m is None:
        return _unknown_machine(ctx, str(machine or ""))
    if ctx.machine_tools is None:
        return {"found": False, "missing": [missing("faults")]}
    code = str(fault_code or "").strip()[:40]
    q = str(query or "").strip()[:300]
    if not code and not q:
        raise ToolInputError("give a fault_code or a query")
    result: dict[str, Any] = {"machine": m.name}
    calls = []
    if code:
        calls.append(("fault_code", "lookup_fault_code", {"code": code}))
    if q or code:
        calls.append(("manual", "search_manuals", {"query": q or code}))
        calls.append(("last_time", "find_similar_work_orders", {"query": code or q}))
    for key, name, args in calls:
        try:
            data, cites = ctx.machine_tools(m.id, name, args)
        except Exception:  # noqa: BLE001 - one machine's sources failing never fails the answer
            result[key] = {"found": False, "note": "could not be read"}
            continue
        for c in cites:
            out.cite(c)
        result[key] = data
    found = any(isinstance(v, dict) and (v.get("found") or v.get("count")) for v in result.values())
    result["found"] = found
    if not found:
        result["missing"] = [missing("faults")]
    return result


def list_machines(ctx: LineContext, out: _Out) -> dict[str, Any]:
    rows = []
    for m in ctx.machines:
        sid = out.cite(Citation(f"machine:{m.id}", "machine", f"Machine {m.name}", _machine_href(m.id)))
        rows.append({"source_id": sid, "name": m.name, "category": m.category, "oem": m.oem, "model": m.model,
                     "risk_score": m.risk_score})
    return {"line": ctx.line_name, "plant": ctx.plant_name, "machines": rows,
            "data_on_file": {k: bool(v) for k, v in (
                ("production_counts", ctx.runs), ("downtime", ctx.events), ("process", ctx.params),
                ("work_orders", ctx.work_orders), ("spares", ctx.parts), ("proposals", ctx.proposals),
                ("robot_alarms", ctx.alarms), ("faults", ctx.machine_tools))}}


# ---- registry -----------------------------------------------------------------------------

def _spec(name: str, desc: str, props: dict[str, Any], required: list[str]) -> ToolSpec:
    return ToolSpec(name, desc, {"type": "object", "properties": props, "required": required,
                                 "additionalProperties": False})


_S = {"type": "string"}
_DATE = {"type": "string", "description": "ISO 8601 date (2026-12-01) or date-time, UTC"}
_M = {"type": "string", "description": "Machine name or id on this line"}
TOOL_SPECS: list[ToolSpec] = [
    _spec("list_machines", "The line's machines, their risk scores, and which data is on file.", {}, []),
    _spec("line_kpis", "OEE, availability, performance, quality for a window (default last 7 days; a bare start "
          "date alone means that day) vs the same length before, per day and shift, and the top losses.",
          {"start": _DATE, "end": _DATE, "days": {"type": "integer", "minimum": 1, "maximum": MAX_DAYS}}, []),
    _spec("downtime_events", "Stops in a window with reasons and minutes, longest first; filter by machine or "
          "reason.", {"start": _DATE, "end": _DATE, "machine": _M, "reason": _S}, []),
    _spec("process_flags", "Process parameters drifting or out of spec and their SPC flags (rule cited).",
          {"machine": _M}, []),
    _spec("machine_troubleshoot", "For one machine: the fault table entry for a code, manual passages, and past "
          "work orders for the same problem.", {"machine": _M, "fault_code": _S, "query": _S}, ["machine"]),
    _spec("work_orders", "Past work orders on the line's machines; filter by machine and words / failure code.",
          {"machine": _M, "query": _S}, []),
    _spec("spares_and_risk", "Key parts with lifecycle status and spares on the shelf, and machine risk scores.",
          {"machine": _M}, []),
    _spec("open_proposals", "Open improvement proposals with payback from the payback calculator.", {}, []),
    _spec("robot_alarms", "Robot alarms from uploaded alarm exports, newest first.",
          {"machine": _M, "start": _DATE, "end": _DATE}, []),
]

_FUNCS: dict[str, Callable[..., dict[str, Any]]] = {
    "list_machines": list_machines, "line_kpis": line_kpis, "downtime_events": downtime_events,
    "process_flags": process_flags, "machine_troubleshoot": machine_troubleshoot, "work_orders": work_orders,
    "spares_and_risk": spares_and_risk, "open_proposals": open_proposals, "robot_alarms": robot_alarms,
}


def execute_tool(ctx: LineContext, name: str, args: Any) -> tuple[dict[str, Any], list[Citation]]:
    """Run a tool by name -> (result, citations for every source_id in it). KeyError for an unknown tool,
    ToolInputError (a ValueError) for bad input."""
    fn = _FUNCS[name]
    spec = next(s for s in TOOL_SPECS if s.name == name)
    if not isinstance(args, dict):
        raise ToolInputError("tool input must be an object")
    props = spec.input_schema["properties"]
    extra = set(args) - set(props)
    if extra:
        raise ToolInputError(f"unexpected argument(s): {sorted(extra)}")
    for req in spec.input_schema["required"]:
        if req not in args:
            raise ToolInputError(f"missing required argument: {req}")
    for k, v in args.items():
        if props[k].get("type") == "integer":
            if v is not None and (not isinstance(v, int) or isinstance(v, bool)):
                raise ToolInputError(f"argument {k} must be a whole number")
        elif v is not None and (not isinstance(v, str) or len(v) > 300):
            raise ToolInputError(f"argument {k} must be a string of at most 300 characters")
    out = _Out()
    data = fn(ctx, out, **args)
    return data, list(out.cites.values())


__all__ = ["DEFAULT_DAYS", "MAX_DAYS", "MISSING", "TOOL_SPECS", "ToolInputError", "downtime_events", "execute_tool",
           "line_kpis", "list_machines", "machine_troubleshoot", "missing", "open_proposals", "process_flags",
           "resolve_machine", "robot_alarms", "spares_and_risk", "window", "work_orders"]
