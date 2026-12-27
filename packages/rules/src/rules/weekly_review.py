"""The weekly line review (brief 212): the maths behind one page per line per week. Deterministic, no model.

* Weeks run Monday 00:00 to the next Monday 00:00 in the PLANT's time zone (so a week is 167 or 169 hours when the
  clocks change). ``Week`` carries both the local Monday and the UTC window.
* The snapshot is frozen on Monday 06:00 plant time for the week that just ended (``snapshot_week``).
* KPIs: availability, performance, quality and OEE from ``rules.shift.rollup`` (ISO 22400-2), against last week and
  the average of the 4 weeks before it.
* Top losses: ``rules.kpi.pareto`` by reason, 5 rows, each with the stop rows behind it.
* Recovered minutes of a verified fix: the fault's before-rate (14 local days before the fix) times the days since,
  less the minutes it still cost; the same counting rule as the fix check (brief 185), in plant days.
* Trust: a week is "not yet trusted" when it has no production counts, a weekday with no data, low reason coverage
  (brief 211, ``COVERAGE_MIN``) or when the data is sample. Reason coverage and the trust badges (brief 214) are inputs
  that may be absent ("coming soon"); an absent input never makes a week look trusted or untrusted by itself.
* ``changed_since_snapshot`` compares a frozen report with a fresh one.
"""
from __future__ import annotations

from types import SimpleNamespace
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from . import downtime as dt
from . import kpi, shift

UTC = timezone.utc
SOURCE = ("ISO 22400-2:2014 KPIs (availability, performance, quality ratio, OEE) via rules.shift.rollup; "
          "losses from rules.kpi.pareto; weeks run Monday to Monday in plant time.")
FIX_SOURCE = "Fix check rule (brief 185): the fault's stops in the 14 plant days before the fix against the days since."
SNAPSHOT_HOUR = 6
FIX_DAYS = 14
TRAILING_WEEKS = 4
COVERAGE_MIN = 0.8              # brief 211: below this share of stop minutes with a reason, a week is not trusted
TOP_LOSSES = 5
CHANGE_EPS = 0.0005             # a share/ratio moved by less than this has not changed
CHANGE_MINUTES = 0.5


def zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001 - unknown zone name: fall back, never fail a report
        return ZoneInfo("UTC")


# ---- weeks ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Week:
    monday: date            # local Monday
    tz: str
    start: datetime         # UTC instant of Monday 00:00 local
    end: datetime           # UTC instant of the next Monday 00:00 local

    @property
    def label(self) -> str:
        y, w, _ = self.monday.isocalendar()
        return f"{y}-W{w:02d}"

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600

    @property
    def sunday(self) -> date:
        return self.monday + timedelta(days=6)

    def as_dict(self) -> dict[str, Any]:
        return {"monday": self.monday.isoformat(), "sunday": self.sunday.isoformat(), "label": self.label, "tz": self.tz,
                "start": self.start.isoformat(), "end": self.end.isoformat(), "hours": round(self.hours, 2)}


def _local_midnight(d: date, tz: str) -> datetime:
    """UTC instant of local 00:00 on ``d``. A day whose midnight does not exist starts at the first valid instant."""
    z = zone(tz)
    naive = datetime.combine(d, time(0, 0))
    local = naive.replace(tzinfo=z)
    return local.astimezone(UTC)


local_midnight = _local_midnight       # public: the UTC instant a plant-local day starts


def week_for_monday(monday: date, tz: str) -> Week:
    if monday.weekday() != 0:
        raise ValueError("a week starts on a Monday")
    return Week(monday, tz, _local_midnight(monday, tz), _local_midnight(monday + timedelta(days=7), tz))


def week_of(when: datetime | date, tz: str) -> Week:
    """The week containing an instant (read in plant time) or a local date."""
    d = when.astimezone(zone(tz)).date() if isinstance(when, datetime) else when
    return week_for_monday(d - timedelta(days=d.weekday()), tz)


def shifted(week: Week, weeks: int) -> Week:
    return week_for_monday(week.monday + timedelta(days=7 * weeks), week.tz)


def snapshot_week(now: datetime, tz: str) -> Week:
    """The week that is due a snapshot at ``now``: the week that ended at the latest Monday 06:00 plant time that has
    passed. Before this Monday's 06:00 that is still the week before last, which already has its snapshot."""
    local = now.astimezone(zone(tz))
    this_monday = local.date() - timedelta(days=local.weekday())
    if local.replace(tzinfo=None) < datetime.combine(this_monday, time(SNAPSHOT_HOUR, 0)):
        this_monday -= timedelta(days=7)
    return week_for_monday(this_monday - timedelta(days=7), tz)


def snapshot_instant(week: Week) -> datetime:
    """When the snapshot of ``week`` was due: the following Monday 06:00 plant time, in UTC."""
    z = zone(week.tz)
    return datetime.combine(week.monday + timedelta(days=7), time(SNAPSHOT_HOUR, 0)).replace(tzinfo=z).astimezone(UTC)


def local_day(t: datetime, tz: str) -> date:
    return t.astimezone(zone(tz)).date()


# ---- conversion from stored rows ---------------------------------------------------------------------------

def periods_from(runs: Sequence[Any]) -> list[kpi.Period]:
    return [kpi.Period(line_id=str(r.line_id) if r.line_id else None, machine_id=str(r.machine_id) if r.machine_id else None,
                       shift=r.shift, start=r.started_at, end=r.ended_at, good=r.good, scrap=r.scrap,
                       ideal_cycle_seconds=r.ideal_cycle_seconds, ref=f"{r.source_file} row {r.source_row}") for r in runs]


def stops_from(events: Sequence[Any]) -> list[kpi.Stop]:
    return [kpi.Stop(line_id=str(e.line_id) if e.line_id else None, machine_id=str(e.machine_id) if e.machine_id else None,
                     start=e.started_at, end=e.ended_at, planned=e.planned, reason_code=e.reason_code,
                     reason_text=e.reason_text, ref=f"{e.source_file} row {e.source_row}") for e in events]


# ---- KPIs --------------------------------------------------------------------------------------------------

KPI_KEYS = (("availability", "Availability"), ("performance", "Performance"), ("quality", "Quality"), ("oee", "OEE"))


def week_kpis(periods: Sequence[kpi.Period], stops: Sequence[kpi.Stop], week: Week) -> dict[str, Any]:
    """The four KPIs of one week (ratios 0..1, None when there is no data). ``unplanned_minutes`` is the time with a
    machine stopped (brief 357): not the downtime, which ``build`` takes from ``rules.downtime``."""
    r = shift.rollup(periods, stops, start=week.start, end=week.end, planned_output=None, safety_events=0,
                     safety_reported=False, spec_flags=0, spc_flags=0)
    return {"availability": r.availability, "performance": r.performance, "quality": r.quality, "oee": r.oee,
            "has_counts": r.has_counts, "unplanned_minutes": r.unplanned_minutes, "stops": r.stops, "good": r.good,
            "scrap": r.scrap}


def _avg(values: Sequence[Optional[float]]) -> Optional[float]:
    got = [v for v in values if v is not None]
    return sum(got) / len(got) if got else None


def _points(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or b is None else round((a - b) * 100, 2)


def kpi_rows(current: Mapping[str, Any], trailing: Sequence[Mapping[str, Any]], *, rows: int, href: str) -> list[dict[str, Any]]:
    """One row per KPI: this week, last week (the newest trailing week), the average of the trailing weeks that
    have data, and the change in percentage points against each. ``trailing`` is newest first."""
    out = []
    for key, label in KPI_KEYS:
        v = current.get(key)
        last = trailing[0].get(key) if trailing else None
        avg = _avg([t.get(key) for t in trailing])
        n_avg = sum(1 for t in trailing if t.get(key) is not None)
        out.append({"key": key, "label": label, "unit": "%", "value": v, "last_week": last, "avg_4w": avg,
                    "avg_weeks": n_avg, "vs_last_points": _points(v, last), "vs_avg_points": _points(v, avg),
                    "reference": "ISO 22400-2:2014; planned downtime excluded from availability",
                    "source": {"label": "Production rows and stops of the week", "href": href, "rows": rows}})
    return out


# ---- losses ------------------------------------------------------------------------------------------------

def top_losses(stops: Sequence[kpi.Stop], week: Week, *, line_href: str, top: int = TOP_LOSSES) -> dict[str, Any]:
    """Pareto by reason of the week's unplanned minutes: the top ``top`` rows and an "others" remainder. Every row
    names the stop rows (their file and row) it adds up, capped so a report stays small."""
    rows = kpi.pareto(stops, "reason", start=week.start, end=week.end)
    total = round(sum(r.minutes for r in rows), 1)
    shown = rows[:top]
    refs: dict[str, list[str]] = {}
    for s in stops:
        if s.planned or s.end <= week.start or s.start >= week.end:
            continue
        refs.setdefault(s.reason_code or s.reason_text or "", []).append(s.ref)
    out = []
    for i, r in enumerate(shown, 1):
        mine = refs.get(r.key if r.key != "none" else "", [])
        out.append({"rank": i, "key": r.key, "label": r.label, "minutes": r.minutes, "stops": r.events,
                    "share": round(r.share, 4), "no_reason": not (r.reason_code or r.reason_text),
                    "rows": mine[:20], "rows_total": len(mine),
                    "source": {"label": "Stop rows with this reason", "href": line_href, "rows": r.events}})
    rest = round(total - sum(x["minutes"] for x in out), 1)
    return {"total_minutes": total, "items": out, "others_minutes": max(rest, 0.0),
            "reference": "Unplanned stop minutes by reason (Pareto), rules.kpi.pareto"}


def reason_share(stops: Sequence[kpi.Stop], week: Week) -> Optional[float]:
    """Share of the week's unplanned minutes that carry a reason code or text (our own count, shown for reference;
    the trust rule uses brief 211's coverage when it is available)."""
    rows = kpi.pareto(stops, "reason", start=week.start, end=week.end)
    total = sum(r.minutes for r in rows)
    if total <= 0:
        return None
    return sum(r.minutes for r in rows if r.reason_code or r.reason_text) / total


# ---- fixes -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class FixIn:
    ticket_id: str
    number: int
    title: str
    machine_id: str
    fault: str
    done_at: datetime


def _fault_match(s: kpi.Stop, fault: str, machine_id: str) -> bool:
    f = fault.strip().lower()
    return (f != "" and s.machine_id == machine_id and not s.planned
            and f in {(s.reason_code or "").strip().lower(), (s.reason_text or "").strip().lower()})


def saved_until(fix: FixIn, stops: Sequence[kpi.Stop], until: datetime, tz: str) -> dict[str, Any]:
    """Minutes not lost because of one fix as of ``until`` (never below 0 as a running total), with the counts."""
    mine = [s for s in stops if _fault_match(s, fix.fault, fix.machine_id)]
    done = local_day(fix.done_at, tz)
    cut = local_day(until, tz)
    elapsed = max(0, min(FIX_DAYS, (cut - done).days))

    def mins(lo: date, hi: date) -> tuple[int, int]:
        sel = [s for s in mine if lo <= local_day(s.start, tz) < hi]
        return len(sel), round(sum((s.end - s.start).total_seconds() for s in sel) / 60)

    b_n, b_min = mins(done - timedelta(days=FIX_DAYS), done)
    a_n, a_min = mins(done, done + timedelta(days=elapsed))
    saved = max(0, round(b_min / FIX_DAYS * elapsed - a_min)) if b_n else 0
    return {"before_stops": b_n, "before_minutes": b_min, "after_stops": a_n, "after_minutes": a_min,
            "elapsed_days": elapsed, "saved": saved, "no_baseline": b_n == 0}


def fix_rows(fixes: Sequence[FixIn], stops: Sequence[kpi.Stop], week: Week, month_start: datetime, *,
             href: str) -> dict[str, Any]:
    """Minutes recovered by verified fixes: this week (saved by the week's end less saved by its start) and month
    to date (saved by the week's end less saved by the month's start). A fix verified after the week's end is not
    counted. A repeat of the fault can make a fix's week figure negative: that is shown, not hidden."""
    items = []
    wk = mtd = 0
    for f in sorted(fixes, key=lambda x: (x.done_at, x.number)):
        if f.done_at >= week.end:
            continue
        end = saved_until(f, stops, week.end, week.tz)
        w = end["saved"] - saved_until(f, stops, week.start, week.tz)["saved"]
        m = end["saved"] - saved_until(f, stops, month_start, week.tz)["saved"]
        wk += w
        mtd += m
        items.append({"ticket_id": f.ticket_id, "number": f"#{f.number}", "title": f.title, "fault": f.fault,
                      "done_at": f.done_at.isoformat(), "week_minutes": w, "month_minutes": m, **end,
                      "source": {"label": f"Ticket #{f.number} and the stops of {f.fault}", "href": f"/tickets/{f.ticket_id}", "rows": end["before_stops"] + end["after_stops"]}})
    return {"week_minutes": wk, "month_minutes": mtd, "count": len(items), "items": items, "reference": FIX_SOURCE,
            "source": {"label": "Verified fix tickets", "href": href, "rows": len(items)}}


# ---- trust -------------------------------------------------------------------------------------------------

def gap_days(periods: Sequence[kpi.Period], stops: Sequence[kpi.Stop], week: Week) -> list[str]:
    """Weekdays (Mon to Fri, plant time) with no production row and no stop at all."""
    have = {local_day(p.start, week.tz) for p in periods if week.start <= p.start < week.end}
    have |= {local_day(s.start, week.tz) for s in stops if week.start <= s.start < week.end}
    return [(week.monday + timedelta(days=i)).isoformat() for i in range(5) if week.monday + timedelta(days=i) not in have]


def trust(*, has_counts: bool, gaps: Sequence[str], coverage: Optional[float], badges: Optional[Sequence[Mapping[str, Any]]],
          sample: bool) -> dict[str, Any]:
    """Not yet trusted when there are no counts, a weekday gap, reason coverage below ``COVERAGE_MIN`` (211) or
    sample data. ``coverage`` None = brief 211 not available yet; ``badges`` None = brief 214 not available yet."""
    reasons: list[str] = []
    if sample:
        reasons.append("Sample data: not from your plant")
    if not has_counts:
        reasons.append("No production counts for this week")
    if gaps:
        reasons.append(f"No data on {len(gaps)} weekday{'' if len(gaps) == 1 else 's'}: {', '.join(gaps)}")
    if coverage is not None and coverage < COVERAGE_MIN:
        reasons.append(f"Only {round(coverage * 100)}% of stop minutes have a reason (needs {round(COVERAGE_MIN * 100)}%)")
    return {"state": "not_yet_trusted" if reasons else "trusted", "reasons": reasons, "gap_days": list(gaps),
            "coverage": {"state": "coming_soon" if coverage is None else "ok", "value": coverage, "min": COVERAGE_MIN},
            "badges": {"state": "coming_soon" if badges is None else "ok", "items": list(badges or [])}, "sample": sample}


# ---- tickets, projects, book (small summaries over rows the store already read) ----------------------------

def team_tickets(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rows are ``{team, opened, closed, overdue}`` per team; sorted by overdue, then opened, then name."""
    out = [{"team": r["team"] or "No team", "opened": int(r["opened"]), "closed": int(r["closed"]), "overdue": int(r["overdue"])}
           for r in rows]
    return sorted(out, key=lambda r: (-r["overdue"], -r["opened"], r["team"].lower()))


def project_risk(status: str, due: Optional[date], last_update: Optional[date], week_end_day: date) -> Optional[str]:
    """Why an open project is at risk this week, or None. Fixed rule: past its due date; or due within 14 days
    with no status update for 14 days."""
    if status not in ("planned", "in_progress") or due is None:
        return None
    if due < week_end_day:
        return f"Past its due date ({due.isoformat()})"
    if due <= week_end_day + timedelta(days=14) and (last_update is None or last_update <= week_end_day - timedelta(days=14)):
        return f"Due {due.isoformat()}, no update for 14 days"
    return None


# ---- the report --------------------------------------------------------------------------------------------

def build(*, line_id: str, line_name: str, week: Week, periods: Sequence[kpi.Period], stops: Sequence[kpi.Stop],
          fixes: Sequence[FixIn], teams: Sequence[Mapping[str, Any]], projects: Sequence[Mapping[str, Any]],
          book_changes: Sequence[Mapping[str, Any]], sample: bool, coverage: Optional[float] = None,
          badges: Optional[Sequence[Mapping[str, Any]]] = None, generated_at: Optional[datetime] = None,
          records: Optional[dt.LineRecords] = None) -> dict[str, Any]:
    """The whole review of one line for one week. ``periods``/``stops`` should span the 4 weeks before it too.
    ``records`` are both downtime records of the week (brief 357); without them it is the stop log in ``stops``."""
    if records is None:
        records = dt.from_log([SimpleNamespace(id=s.ref, line_id=s.line_id, machine_id=s.machine_id,
                                               started_at=s.start, ended_at=s.end, planned=s.planned,
                                               reason_code=s.reason_code, reason_text=s.reason_text,
                                               source_file=None, source_row=None) for s in stops])
    down = dt.choose(records, week.start, week.end)
    refs = {s.ref for s in stops}
    lost = [kpi.Stop(line_id=x.line_id, machine_id=x.machine_id, start=x.started_at, end=x.ended_at, planned=False,
                     reason_code=x.reason_code, reason_text=x.reason_text,
                     ref=f"{x.source_file} row {x.source_row}" if x.source_file or x.id not in refs else x.id)
            for x in down.records]
    base = f"/lines/{line_id}"
    kpi_href = f"{base}/kpis?from={week.monday.isoformat()}&to={week.sunday.isoformat()}"
    cur = week_kpis(periods, stops, week)
    trailing = [week_kpis(periods, stops, shifted(week, -i)) for i in range(1, TRAILING_WEEKS + 1)]
    rows = sum(1 for p in periods if week.start <= p.start < week.end) + sum(1 for s in stops if week.start <= s.start < week.end)
    month_start = _local_midnight(week.monday.replace(day=1) if week.monday.month == week.sunday.month
                                  else week.sunday.replace(day=1), week.tz)
    # month to date = the month that contains the week's last day, from its first day (or the week's start if later)
    month_start = max(_local_midnight(week.sunday.replace(day=1), week.tz), week.start - timedelta(days=366)) \
        if False else _local_midnight(week.sunday.replace(day=1), week.tz)
    gaps = gap_days(periods, [*stops, *lost], week)
    own_cov = reason_share(lost, week)
    return {
        "version": 1, "line_id": line_id, "line_name": line_name, "week": week.as_dict(), "sample": sample,
        "generated_at": (generated_at or datetime.now(UTC)).isoformat(), "reference": SOURCE,
        "kpis": kpi_rows(cur, trailing, rows=rows, href=kpi_href),
        "has_counts": cur["has_counts"], "unplanned_minutes": down.stopped_minutes, "stops": down.stops,
        "downtime_minutes": down.minutes, "downtime_words": dt.source_words([down.source]), "downtime": dt.summary(down),
        "losses": top_losses(lost, week, line_href=f"{base}/data?from={week.monday.isoformat()}&to={week.sunday.isoformat()}"),
        "fixes": fix_rows(fixes, stops, week, month_start, href=f"/tickets?line={line_id}&status=verified"),
        "tickets": {"teams": team_tickets(teams), "source": {"label": "Tickets of this line", "href": f"/tickets?line={line_id}", "rows": sum(int(t["opened"]) for t in teams)}},
        "projects": {"at_risk": list(projects), "source": {"label": "Projects of this line", "href": f"{base}/projects", "rows": len(projects)}},
        "book": {"changes": list(book_changes), "source": {"label": "Line book changes", "href": f"{base}/changes", "rows": len(book_changes)}},
        "reason_share": own_cov,
        "trust": trust(has_counts=cur["has_counts"], gaps=gaps, coverage=coverage, badges=badges, sample=sample),
    }


NOT_READ_REASON = "Part of the week was not read, so the numbers are from the rest"


def with_not_read(report: Mapping[str, Any], not_read: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """The report saying what of its week was not read (brief 358). Nothing missing: the report as it was."""
    if not not_read:
        return dict(report)
    t = dict(report["trust"])
    if NOT_READ_REASON not in t["reasons"]:
        t["reasons"] = [*t["reasons"], NOT_READ_REASON]
    t["state"] = "not_yet_trusted"
    return {**report, "not_read": dict(not_read), "trust": t}


def from_store(inputs: Mapping[str, Any], week: Week, *, generated_at: Optional[datetime] = None) -> dict[str, Any]:
    """``store.weekly_review.read_inputs`` -> the report. The one place stored rows become rules inputs, so the API
    (live view) and the worker (snapshot) cannot disagree."""
    stops = stops_from(inputs["events"])
    fixes = [FixIn(ticket_id=f["ticket_id"], number=int(f["number"]), title=f["title"], machine_id=f["machine_id"],
                   fault=f["fault"], done_at=f["done_at"]) for f in inputs["fixes"]]
    end_day = week.monday + timedelta(days=7)
    risky = []
    for p in inputs["projects"]:
        why = project_risk(p["status"], p["due_date"], p["last_update"], end_day)
        if why:
            risky.append({"id": p["id"], "title": p["title"], "status": p["status"], "owner": p["owner"],
                          "due_date": p["due_date"].isoformat(), "reason": why})
    risky.sort(key=lambda r: (r["due_date"], r["title"]))
    report = build(line_id=inputs["line_id"], line_name=inputs["line_name"], week=week, periods=periods_from(inputs["runs"]),
                 stops=stops, fixes=fixes, teams=inputs["teams"], projects=risky, book_changes=inputs["book"],
                 sample=bool(inputs["sample"]), coverage=inputs.get("coverage"), badges=inputs.get("badges"),
                 generated_at=generated_at, records=inputs.get("downtime"))
    return with_not_read(report, inputs.get("not_read"))


# ---- changed since the snapshot ----------------------------------------------------------------------------

def figures(report: Mapping[str, Any]) -> dict[str, float]:
    """The numbers a meeting reads, flat and keyed, for comparing a frozen report with a fresh one."""
    out: dict[str, float] = {}
    for k in report.get("kpis", []):
        if k.get("value") is not None:
            out[f"kpi.{k['key']}"] = float(k["value"])
    out["downtime.stopped_minutes"] = float(report.get("unplanned_minutes") or 0)
    if "downtime_minutes" in report:        # published since brief 357
        out["downtime.minutes"] = float(report["downtime_minutes"])
    for item in report.get("losses", {}).get("items", []):
        out[f"loss.{item['key']}"] = float(item["minutes"])
    fx = report.get("fixes", {})
    out["fixes.week"] = float(fx.get("week_minutes") or 0)
    out["fixes.month"] = float(fx.get("month_minutes") or 0)
    for t in report.get("tickets", {}).get("teams", []):
        for f in ("opened", "closed", "overdue"):
            out[f"tickets.{t['team']}.{f}"] = float(t[f])
    out["projects.at_risk"] = float(len(report.get("projects", {}).get("at_risk", [])))
    out["book.changes"] = float(len(report.get("book", {}).get("changes", [])))
    return out


def changed_since_snapshot(frozen: Mapping[str, Any], live: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What moved since the freeze: a figure that now differs (a late import, a correction, a ticket closed late)."""
    a, b = figures(frozen), figures(live)
    out = []
    for key in sorted(set(a) | set(b)):
        if key == "downtime.minutes" and key not in a:
            continue        # published before the added-up figure existed: there is nothing it was signed with
        x, y = a.get(key), b.get(key)
        eps = CHANGE_EPS if key.startswith("kpi.") else CHANGE_MINUTES if "minutes" in key or key.startswith(("loss.", "fixes.")) else 0.5
        if x is None or y is None or abs(x - y) >= eps:
            out.append({"key": key, "was": x, "now": y})
    return out


__all__ = ["COVERAGE_MIN", "FIX_DAYS", "FixIn", "SNAPSHOT_HOUR", "TOP_LOSSES", "TRAILING_WEEKS", "Week", "build",
           "changed_since_snapshot", "figures", "fix_rows", "from_store", "gap_days", "kpi_rows", "local_day", "periods_from",
           "project_risk", "reason_share", "saved_until", "shifted", "snapshot_instant", "snapshot_week", "stops_from",
           "team_tickets", "top_losses", "trust", "week_for_monday", "with_not_read", "week_kpis", "week_of", "zone"]
