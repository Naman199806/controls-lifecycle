"""A pilot plant connected in a week (brief 243): starter import templates and the pilot-ready checklist.

Fixed rules, no AI, no I/O, no clock (the caller passes ``today``). Read-only toward the plant: nothing here
writes to a PLC, MES or CMMS.

**Starter templates.** For the exports a plant already has (MaintainX, Fiix, UpKeep, Limble, SAP PM work orders;
an MES downtime report as CSV or Excel; a generic SQL view) the column -> field mapping is written down once, so
the first import from that system asks no questions. A template is only a pre-filled mapping: the person still
sees the preview and confirms, and the confirmed mapping is then saved per source like any other (brief 145).
``match_template`` picks a template only when every one of its headers is in the file.

**Pilot-ready checklist.** Six lines, each one fixed rule (``PILOT_READY_SOURCE``). Each line says pass or fail,
the number it is based on, and the fix.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Mapping, Optional, Sequence

from parser.tables import fold_header

RULE_VERSION = "pilot-ready-1"
MIN_STOP_DAYS = 14
MIN_REASON_COVERAGE = 80          # percent of stops that carry a reason
MIN_TRUST = 75                    # percent of the line's KPIs the data-trust check (214) rates "trusted"
PILOT_READY_SOURCE = (
    f"Racklore pilot-ready rule {RULE_VERSION}: a line is ready for a pilot when it has at least {MIN_STOP_DAYS} days "
    f"of stops, a reason on at least {MIN_REASON_COVERAGE}% of them, an owner, a data-trust score (the share of its "
    f"KPIs rated trusted by the data-quality check) of at least {MIN_TRUST}%, a shift calendar with at least one "
    "counted shift, and a baseline locked for the case study. Every line is counted from the plant's own records.")

Group = Literal["cmms", "mes"]


# ---- starter templates --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ImportTemplate:
    key: str
    name: str
    group: Group
    target: Literal["stops", "work_orders"]
    source_name: str                      # what the saved mapping is called, so the next file finds it
    file_type: str                        # what the export usually is
    sample: str                           # file name under tests/fixtures/pilot_ready
    mapping: Mapping[str, str]            # header -> field ("notes" keeps the column as a note)
    how_to_export: str


def _wo(key: str, name: str, source: str, sample: str, mapping: dict[str, str], how: str) -> ImportTemplate:
    return ImportTemplate(key, name, "cmms", "work_orders", source, "CSV", sample, mapping, how)


TEMPLATES: tuple[ImportTemplate, ...] = (
    _wo("maintainx", "MaintainX work orders", "MaintainX work orders", "maintainx_work_orders.csv", {
        "Id": "external_id", "Title": "description", "Description": "notes", "Status": "notes", "Priority": "notes",
        "Asset": "machine", "Location": "notes", "Created At": "opened_at", "Completed At": "closed_at",
        "Work Type": "type", "Categories": "notes"},
        "Work Orders, filter the dates, Export as CSV."),
    _wo("fiix", "Fiix work orders", "Fiix work orders", "fiix_work_orders.csv", {
        "Work Order ID": "external_id", "Description": "description", "Asset": "machine",
        "Maintenance Type": "type", "Date Created": "opened_at", "Date Completed": "closed_at",
        "Actual Downtime (hrs)": "downtime", "Priority": "notes"},
        "Work Orders list, choose the columns above, Export to CSV."),
    _wo("upkeep", "UpKeep work orders", "UpKeep work orders", "upkeep_work_orders.csv", {
        "ID": "external_id", "Title": "description", "Description": "notes", "Asset": "machine", "Category": "notes",
        "Created On": "opened_at", "Completed On": "closed_at", "Priority": "notes", "Status": "notes"},
        "Work Orders, Export, CSV."),
    _wo("limble", "Limble tasks", "Limble tasks", "limble_tasks.csv", {
        "Task ID": "external_id", "Task Name": "description", "Asset": "machine", "Task Type": "type",
        "Date Created": "opened_at", "Date Completed": "closed_at", "Downtime (hours)": "downtime",
        "Failure Code": "failure_code"},
        "Tasks, Reports, export the task list as CSV."),
    _wo("sap_pm", "SAP PM orders", "SAP PM orders", "sap_pm_orders.csv", {
        "Order": "external_id", "Short text": "description", "Equipment": "machine", "Order Type": "type",
        "Created On": "opened_at", "Actual Finish": "closed_at", "Cause Code": "failure_code"},
        "IW38 (order list), layout with the columns above, export to a spreadsheet and save as CSV."),
    ImportTemplate("mes_csv", "MES downtime report (CSV)", "mes", "stops", "MES downtime report", "CSV",
                   "mes_downtime.csv", {"Start Time": "start", "End Time": "end", "Equipment": "machine",
                                        "Reason Code": "fault_code", "Reason Text": "reason", "Shift": "shift",
                                        "Planned": "planned"},
                   "Downtime report, date range, export to CSV."),
    ImportTemplate("mes_excel", "MES downtime report (Excel)", "mes", "stops", "MES downtime sheet", "Excel",
                   "mes_downtime_sheet.xlsx", {"Date": "date", "From": "start", "To": "end", "Machine": "machine",
                                               "Downtime Reason": "reason", "Shift": "shift"},
                   "Save the downtime report as .xlsx, one row per stop."),
    ImportTemplate("sql_view", "Generic SQL view", "mes", "stops", "SQL view of stops", "CSV",
                   "sql_view_stops.csv", {"event_id": "notes", "machine_name": "machine", "start_ts": "start",
                                          "end_ts": "end", "duration_seconds": "duration", "fault_code": "fault_code",
                                          "reason": "reason", "shift_code": "shift"},
                   "Run the view in your SQL client and save the result as CSV."),
)
BY_KEY: dict[str, ImportTemplate] = {t.key: t for t in TEMPLATES}


def match_template(headers: Sequence[str]) -> Optional[ImportTemplate]:
    """The template whose headers are all in the file (the most specific one when several fit), else None."""
    have = {fold_header(h) for h in headers}
    fits = [t for t in TEMPLATES if {fold_header(h) for h in t.mapping} <= have]
    return max(fits, key=lambda t: len(t.mapping), default=None)


def mapping_for(template: ImportTemplate, headers: Sequence[str]) -> dict[str, str]:
    """header -> field for this file: the template's choice, and any header the template does not know kept as a
    note (never dropped silently)."""
    by_fold = {fold_header(h): f for h, f in template.mapping.items()}
    return {h: by_fold.get(fold_header(h), "notes") for h in headers}


# ---- the checklist ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PilotReadyInput:
    today: date
    stop_count: int = 0
    first_stop: Optional[date] = None
    last_stop: Optional[date] = None
    stops_with_reason: int = 0
    owners: Sequence[str] = ()                 # who owns the line in the org chart (223)
    kpis_trusted: int = 0                      # of the line's KPIs, how many the data-quality check (214) rates trusted
    kpis_total: int = 0
    shift_count: int = 0                       # shifts in the line's shift calendar
    baseline_locked_on: Optional[date] = None  # the baseline locked for the case study (215)


@dataclass(frozen=True)
class ReadyItem:
    key: str
    title: str
    passed: bool
    number: str                                # the number the rule used, in words
    rule: str                                  # the fixed rule, in words
    fix: Optional[str]                         # what to do; None when passed
    fix_to: str                                # where in the app the fix is done (a route key the web maps)


@dataclass(frozen=True)
class PilotReady:
    items: tuple[ReadyItem, ...]
    passed: int
    total: int
    ready: bool
    rule_version: str = RULE_VERSION
    source: str = PILOT_READY_SOURCE


def stop_days(i: PilotReadyInput) -> int:
    if i.first_stop is None or i.last_stop is None:
        return 0
    return max(0, (i.last_stop - i.first_stop).days + 1)


def reason_coverage(i: PilotReadyInput) -> Optional[int]:
    if i.stop_count <= 0:
        return None
    return int(100 * i.stops_with_reason / i.stop_count)       # floor: 79.9% does not pass an 80% rule


def trust_score(i: PilotReadyInput) -> Optional[int]:
    if i.kpis_total <= 0:
        return None
    return int(100 * i.kpis_trusted / i.kpis_total)


def days_since_first_data(first: Optional[date], today: date) -> Optional[int]:
    return None if first is None else max(0, (today - first).days)


def check(i: PilotReadyInput) -> PilotReady:
    days = stop_days(i)
    cov = reason_coverage(i)
    trust = trust_score(i)
    items = (
        ReadyItem("stop_days", "At least 14 days of stops", days >= MIN_STOP_DAYS,
                  f"{days} day{'s' if days != 1 else ''} of stops" if i.stop_count else "no stops yet",
                  f"first to last stop spans {MIN_STOP_DAYS} days or more",
                  None if days >= MIN_STOP_DAYS else f"Import {MIN_STOP_DAYS - days} more day"
                  f"{'s' if MIN_STOP_DAYS - days != 1 else ''} of stops (a CMMS or MES export, or connect the line).",
                  "import"),
        ReadyItem("reason_coverage", "Stop reasons on 80% of stops or more",
                  cov is not None and cov >= MIN_REASON_COVERAGE,
                  "no stops to count" if cov is None else f"{cov}% of {i.stop_count} stops have a reason",
                  f"at least {MIN_REASON_COVERAGE}% of stops carry a reason",
                  None if cov is not None and cov >= MIN_REASON_COVERAGE else
                  "Map the reason column in the import, or have operators pick a reason at the machine.",
                  "stop-reasons"),
        ReadyItem("owner", "The line has an owner", bool(i.owners),
                  ", ".join(i.owners) if i.owners else "no owner set", "someone in the org chart owns the line",
                  None if i.owners else "Give the line an owner in the org chart.", "org"),
        ReadyItem("data_trust", "Data trust score at or above 75%",
                  trust is not None and trust >= MIN_TRUST,
                  "no KPIs to check yet" if trust is None
                  else f"{trust}% ({i.kpis_trusted} of {i.kpis_total} KPIs trusted)",
                  f"at least {MIN_TRUST}% of the line's KPIs are rated trusted",
                  None if trust is not None and trust >= MIN_TRUST else
                  "Open the data-quality page and fix the signals it flags (frozen, gaps, stuck counters).",
                  "data-quality"),
        ReadyItem("shift_calendar", "A counted shift calendar", i.shift_count >= 1,
                  f"{i.shift_count} shift{'s' if i.shift_count != 1 else ''}", "the shift calendar has at least one shift",
                  None if i.shift_count >= 1 else "Add the line's shifts so numbers are counted per shift.", "shifts"),
        ReadyItem("baseline", "A baseline locked for the case study", i.baseline_locked_on is not None,
                  f"locked on {i.baseline_locked_on.isoformat()}" if i.baseline_locked_on else "not locked",
                  "the before-pilot baseline is locked and no longer moves",
                  None if i.baseline_locked_on else "Lock the baseline once the first 14 days of stops are in.",
                  "baseline"),
    )
    n = sum(1 for x in items if x.passed)
    return PilotReady(items=items, passed=n, total=len(items), ready=n == len(items))


def line_status(r: PilotReady, *, has_data: bool) -> Literal["ready", "in_progress", "no_data"]:
    if r.ready:
        return "ready"
    return "in_progress" if has_data else "no_data"


__all__ = ["BY_KEY", "MIN_REASON_COVERAGE", "MIN_STOP_DAYS", "MIN_TRUST", "PILOT_READY_SOURCE", "RULE_VERSION",
           "TEMPLATES", "ImportTemplate", "PilotReady", "PilotReadyInput", "ReadyItem", "check",
           "days_since_first_data", "line_status", "mapping_for", "match_template", "reason_coverage", "stop_days",
           "trust_score"]
