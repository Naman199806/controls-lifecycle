"""The starter library (docs/departments.md). Each definition names its formula, its source, the data it needs and
the Racklore module that feeds it. "Racklore definition" means no published standard defines it: the formula here is
the definition."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DEPARTMENTS = {
    "plant_leadership": "Plant leadership",
    "production": "Production",
    "maintenance": "Maintenance and reliability",
    "quality": "Quality",
    "controls": "Controls and automation",
    "process_engineering": "Process engineering",
    "continuous_improvement": "Continuous improvement",
    "npi": "NPI / launch",
}

#: module key -> (name, page that feeds it)
MODULES = {
    "line_data": ("Line data", "/add-data"),
    "work_orders": ("Work orders", "/work-orders"),
    "tickets": ("Tickets", "/tickets"),
    "connections": ("Live connections", "/settings/integrations/connections"),
    "plc": ("PLC change tracking", "/lines"),
    "process": ("Process parameters", "/lines"),
    "projects": ("Projects", "/projects"),
    "department_work": ("Department work", "/tickets"),
    "goals": ("Goals", ""),  # no link until the goals pages (brief 225) exist: /goals is a 404 today
    "not_connected": ("a source not connected yet", "/settings/integrations"),
}

ISO = "ISO 22400-2:2014, Key performance indicators for manufacturing operations management"
SMRP = "SMRP Best Practices (Society for Maintenance & Reliability Professionals)"
AIAG_SPC = "AIAG Statistical Process Control (SPC) reference manual; ISO 22514-2"
RL = "Racklore definition"


@dataclass(frozen=True)
class KpiDef:
    key: str
    name: str
    department_key: str
    unit: str
    direction: Literal["up", "down"]
    grain: Literal["day", "week"]
    owner_kind: Literal["line", "machine", "team", "person", "department"]
    formula_text: str
    source: str
    owner_kinds: tuple[str, ...]
    data_needed: str
    module: str
    feed_hint: str
    custom: bool = False


L, M, D = "line", "machine", "department"


def _d(key, name, dept, unit, direction, kinds, formula, source, needs, module, grain="day") -> KpiDef:
    return KpiDef(key=key, name=name, department_key=dept, unit=unit, direction=direction, grain=grain,
                  owner_kind=kinds[0], formula_text=formula, source=source, owner_kinds=kinds, data_needed=needs,
                  module=module, feed_hint=f"Fed by {MODULES[module][0]}: {needs}.")


COUNTS = "production counts and the stop log of the line"
P, MT, Q, C, PE, CI, N, PL = ("production", "maintenance", "quality", "controls", "process_engineering",
                              "continuous_improvement", "npi", "plant_leadership")

DEFS: tuple[KpiDef, ...] = (
    _d("oee", "OEE", P, "%", "up", (L, M, D), "Availability x performance x quality rate", f"{ISO}: OEE index",
       COUNTS, "line_data"),
    _d("availability", "Availability", P, "%", "up", (L, M, D), "Run time / planned production time",
       f"{ISO}: availability", COUNTS, "line_data"),
    _d("performance", "Performance", P, "%", "up", (L, M, D), "Ideal cycle time x total count / run time",
       f"{ISO}: effectiveness", COUNTS + ", with the ideal cycle time", "line_data"),
    _d("quality_rate", "Quality rate", P, "%", "up", (L, M, D), "Good count / total count",
       f"{ISO}: quality ratio", "good and scrap counts", "line_data"),
    _d("schedule_attainment", "Schedule attainment", P, "%", "up", (L, D), "Good count / scheduled count",
       f"{RL} (common production measure)", "a production schedule with the planned quantity per shift",
       "not_connected"),
    _d("units_per_labour_hour", "Units per labour hour", P, "units/h", "up", (L, D),
       "Good count / paid labour hours of the whole shift", f"{RL} (labour productivity)",
       "total labour hours per shift and line, never per person", "not_connected"),

    _d("mttr", "MTTR", MT, "min", "down", (M, L, D), "Unplanned stop time / failures",
       f"{SMRP}: Mean Time To Repair", "machine stops in the stop log", "line_data", "week"),
    _d("mtbf", "MTBF", MT, "h", "up", (M, L, D), "Operating time / failures",
       f"{SMRP}: Mean Time Between Failures", "machine stops and production periods", "line_data", "week"),
    _d("pm_compliance", "PM compliance", MT, "%", "up", (M, L, D), "PMs done by their due date / PMs due",
       f"{SMRP}: PM and PdM Compliance", "PM tickets with a due date", "tickets", "week"),
    _d("planned_work_pct", "Planned work", MT, "%", "up", (D,), "Planned work hours / total maintenance hours",
       f"{SMRP}: Planned Work", "labour hours per work order, from the CMMS export", "not_connected", "week"),
    _d("backlog_weeks", "Backlog weeks", MT, "weeks", "down", (D,), "Backlog labour hours / weekly crew hours",
       f"{SMRP}: Planned Backlog", "estimated hours on open work orders and weekly crew hours", "not_connected",
       "week"),
    _d("repeat_faults", "Repeat faults", MT, "faults", "down", (M, L, D),
       "Faults seen 3 or more times on one machine in the last 28 days",
       f"{RL} (repeat fault grouping rules)", "work orders with a description or failure code", "work_orders",
       "week"),

    _d("first_pass_yield", "First pass yield", Q, "%", "up", (L, D), "Units good the first time / units started",
       f"{ISO}: first pass yield", "rework counts from the MES or inspection", "not_connected"),
    _d("scrap_pct", "Scrap", Q, "%", "down", (L, M, D), "Scrap count / total count", f"{ISO}: scrap ratio",
       "good and scrap counts", "line_data"),
    _d("defect_ppm", "Defect PPM", Q, "ppm", "down", (L, M, D), "Scrapped units / total count x 1,000,000",
       f"{RL} (parts per million defective)", "good and scrap counts", "line_data"),
    _d("open_holds", "Open holds", Q, "holds", "down", (L, D), "Quality hold tickets open at the end of the period",
       RL, "quality hold tickets", "tickets"),
    _d("customer_complaints", "Customer complaints", Q, "complaints", "down", (D,),
       "Customer complaints received in the period", RL, "a customer complaint record or export", "not_connected",
       "week"),
    _d("cost_of_poor_quality", "Cost of poor quality", Q, "cost", "down", (D,),
       "Internal failure cost + external failure cost", "ASQ cost of quality (internal and external failure costs)",
       "scrap, rework and warranty costs", "not_connected", "week"),

    _d("data_trust", "Data trust", C, "%", "up", (L, D), "KPI inputs rated trusted / KPI inputs with enough data",
       f"{RL} (data quality rules)", "a live connection with mapped signals", "connections"),
    _d("plc_changes_reviewed", "PLC changes reviewed", C, "%", "up", (M, L, D),
       "PLC changes linked to an approved change request / PLC changes", f"{RL} (management of change)",
       "PLC program versions and change requests", "plc", "week"),
    _d("alarms_per_operator_hour", "Alarms per operator per hour", C, "alarms/h", "down", (L, D),
       "Annunciated alarms / operator position hours", "ANSI/ISA-18.2-2016, alarm system performance metrics",
       "an alarm journal and the number of operator positions", "not_connected"),

    _d("cpk", "Cpk", PE, "", "up", (M, L, D),
       "min(USL - mean, mean - LSL) / (3 x sigma within), of the weakest parameter", AIAG_SPC,
       "process parameter samples with spec limits", "process", "week"),
    _d("ppk", "Ppk", PE, "", "up", (M, L, D),
       "min(USL - mean, mean - LSL) / (3 x sigma overall), of the weakest parameter", AIAG_SPC,
       "process parameter samples with spec limits", "process", "week"),
    _d("cycle_time_vs_standard", "Cycle time vs standard", PE, "%", "down", (L, M, D),
       "Actual cycle time (run time / total count) / ideal cycle time", f"{ISO}: inverse of effectiveness",
       COUNTS + ", with the ideal cycle time", "line_data"),
    _d("open_eng_changes", "Open engineering changes", PE, "changes", "down", (D,),
       "Engineering change tickets open now", RL, "engineering change tickets", "department_work"),

    _d("verified_minutes", "Verified minutes recovered", CI, "min", "up", (D,),
       "For each project proven improved: points gained x planned production minutes after",
       f"{RL} (before/after project check)", "finished projects with a result check", "projects", "week"),
    _d("verified_savings", "Verified savings", CI, "cost", "up", (D,),
       "Verified minutes x the plant's own downtime cost per minute", f"{RL} (before/after project check)",
       "proven projects and the machine's downtime cost", "projects", "week"),
    _d("projects_on_time", "Projects closed on time", CI, "%", "up", (D,),
       "Projects closed by their due date / closed projects with a due date", RL, "projects with due dates",
       "projects", "week"),

    _d("gates_on_time", "Gates on time", N, "%", "up", (D,),
       "Launch gates (milestones of NPI projects) done by their date / gates due", "AIAG APQP phase gates",
       "NPI projects with milestones", "projects", "week"),
    _d("weeks_to_rate", "Weeks to rate", N, "weeks", "down", (D,),
       "Weeks from start of production to the first week at rate, per launch", f"{RL} (run at rate)",
       "each launch's start of production and target rate", "not_connected", "week"),
    _d("ppap_status", "PPAP status", N, "open items", "down", (D,), "PPAP items open now",
       "AIAG Production Part Approval Process (PPAP), 4th ed.", "PPAP item tickets", "department_work", "week"),

    _d("cost_of_downtime", "Cost of downtime", PL, "cost", "down", (D,),
       "Unplanned stop minutes x the plant's own cost per minute", f"{RL} (the plant's own cost rate)",
       "the stop log and a downtime cost per hour on the machines", "line_data"),
    _d("goals_on_track", "Goals on track", PL, "%", "up", (D,), "Goals on track / agreed goals", RL,
       "agreed goals with check-ins", "goals", "week"),
)

_BY_KEY = {d.key: d for d in DEFS}


def get_def(key: str) -> KpiDef | None:
    return _BY_KEY.get(key)
