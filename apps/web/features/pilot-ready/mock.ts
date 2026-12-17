/** Offline sample for pilot ready (no API configured). Synthetic. In sample mode the templates are the same eight as
 *  rules/pilot_ready.py serves (the API is the source of truth when one is configured). */
import type { Dashboard, ImportTemplate, PilotReady, Proof, ReadyItem } from "./types";

const t = (key: string, name: string, group: ImportTemplate["group"], target: ImportTemplate["target"], source_name: string,
  file_type: string, sample: string, mapping: Record<string, string>, how_to_export: string): ImportTemplate =>
  ({ key, name, group, target, source_name, file_type, sample, headers: Object.keys(mapping), mapping, how_to_export });

export const SAMPLE_TEMPLATES: ImportTemplate[] = [
  t("maintainx", "MaintainX work orders", "cmms", "work_orders", "MaintainX work orders", "CSV", "maintainx_work_orders.csv", {
    Id: "external_id", Title: "description", Description: "notes", Status: "notes", Priority: "notes", Asset: "machine", Location: "notes",
    "Created At": "opened_at", "Completed At": "closed_at", "Work Type": "type", Categories: "notes" }, "Work Orders, filter the dates, Export as CSV."),
  t("fiix", "Fiix work orders", "cmms", "work_orders", "Fiix work orders", "CSV", "fiix_work_orders.csv", {
    "Work Order ID": "external_id", Description: "description", Asset: "machine", "Maintenance Type": "type", "Date Created": "opened_at",
    "Date Completed": "closed_at", "Actual Downtime (hrs)": "downtime", Priority: "notes" }, "Work Orders list, choose the columns above, Export to CSV."),
  t("upkeep", "UpKeep work orders", "cmms", "work_orders", "UpKeep work orders", "CSV", "upkeep_work_orders.csv", {
    ID: "external_id", Title: "description", Description: "notes", Asset: "machine", Category: "notes", "Created On": "opened_at",
    "Completed On": "closed_at", Priority: "notes", Status: "notes" }, "Work Orders, Export, CSV."),
  t("limble", "Limble tasks", "cmms", "work_orders", "Limble tasks", "CSV", "limble_tasks.csv", {
    "Task ID": "external_id", "Task Name": "description", Asset: "machine", "Task Type": "type", "Date Created": "opened_at",
    "Date Completed": "closed_at", "Downtime (hours)": "downtime", "Failure Code": "failure_code" }, "Tasks, Reports, export the task list as CSV."),
  t("sap_pm", "SAP PM orders", "cmms", "work_orders", "SAP PM orders", "CSV", "sap_pm_orders.csv", {
    Order: "external_id", "Short text": "description", Equipment: "machine", "Order Type": "type", "Created On": "opened_at",
    "Actual Finish": "closed_at", "Cause Code": "failure_code" }, "IW38 (order list), layout with the columns above, export to a spreadsheet and save as CSV."),
  t("mes_csv", "MES downtime report (CSV)", "mes", "stops", "MES downtime report", "CSV", "mes_downtime.csv", {
    "Start Time": "start", "End Time": "end", Equipment: "machine", "Reason Code": "fault_code", "Reason Text": "reason", Shift: "shift",
    Planned: "planned" }, "Downtime report, date range, export to CSV."),
  t("mes_excel", "MES downtime report (Excel)", "mes", "stops", "MES downtime sheet", "Excel", "mes_downtime_sheet.xlsx", {
    Date: "date", From: "start", To: "end", Machine: "machine", "Downtime Reason": "reason", Shift: "shift" },
    "Save the downtime report as .xlsx, one row per stop."),
  t("sql_view", "Generic SQL view", "mes", "stops", "SQL view of stops", "CSV", "sql_view_stops.csv", {
    event_id: "notes", machine_name: "machine", start_ts: "start", end_ts: "end", duration_seconds: "duration", fault_code: "fault_code",
    reason: "reason", shift_code: "shift" }, "Run the view in your SQL client and save the result as CSV."),
];

const item = (key: string, title: string, passed: boolean, number: string, rule: string, fix: string, fix_to: string): ReadyItem =>
  ({ key, title, passed, number, rule, fix: passed ? null : fix, fix_to });

const SOURCE = "Racklore pilot-ready rule pilot-ready-1 (sample).";

export function sampleReady(lineId: string, baselineLocked = false): PilotReady {
  const ready = lineId === "l-ready";
  const none = lineId === "l-new";
  const items = [
    item("stop_days", "At least 14 days of stops", !none, none ? "no stops yet" : "21 days of stops", "first to last stop spans 14 days or more", "Import 14 more days of stops (a CMMS or MES export, or connect the line).", "import"),
    item("reason_coverage", "Stop reasons on 80% of stops or more", ready, none ? "no stops to count" : ready ? "92% of 310 stops have a reason" : "64% of 310 stops have a reason", "at least 80% of stops carry a reason", "Map the reason column in the import, or have operators pick a reason at the machine.", "stop-reasons"),
    item("owner", "The line has an owner", !none, none ? "no owner set" : "Dana Ruiz", "someone in the org chart owns the line", "Give the line an owner in the org chart.", "org"),
    item("data_trust", "Data trust score at or above 75%", ready, ready ? "100% (4 of 4 KPIs trusted)" : "50% (2 of 4 KPIs trusted)", "at least 75% of the line's KPIs are rated trusted", "Open the data-quality page and fix the signals it flags (frozen, gaps, stuck counters).", "data-quality"),
    item("shift_calendar", "A counted shift calendar", !none, none ? "0 shifts" : "3 shifts", "the shift calendar has at least one shift", "Add the line's shifts so numbers are counted per shift.", "shifts"),
    item("baseline", "A baseline locked for the case study", ready || baselineLocked, ready ? "locked on 2026-11-20" : baselineLocked ? "locked on 2026-12-01" : "not locked", "the before-pilot baseline is locked and no longer moves", "Lock the baseline once the first 14 days of stops are in.", "baseline"),
  ];
  const passed = items.filter((i) => i.passed).length;
  return { line_id: lineId, line: ready ? "Line 3" : none ? "Line 5" : "Line 4", items, passed, total: 6, ready: passed === 6,
    status: passed === 6 ? "ready" : none ? "no_data" : "in_progress", first_data: none ? null : "2026-11-01",
    days_since_first_data: none ? null : 30, rule_version: "pilot-ready-1", source: SOURCE };
}

export function sampleDashboard(): Dashboard {
  const lines = ["l-ready", "l-part", "l-new"].map((id) => {
    const r = sampleReady(id);
    return { line_id: id, line: r.line, plant: "Lakeside Bottling (sample)", status: r.status, passed: r.passed, total: r.total,
      failing: r.items.filter((i) => !i.passed).map((i) => i.title), first_data: r.first_data, days_since_first_data: r.days_since_first_data,
      first_win: id === "l-ready" ? "Found the repeat Filler jam: 4 stops in 3 weeks, fixed at the bowl probe" : null,
      first_win_at: id === "l-ready" ? "2026-11-20T10:00:00Z" : null };
  });
  return { lines, ready: 1, next_cursor: null };
}

export const SAMPLE_PROOF: Proof = {
  statement: "Racklore reads from the plant and never writes to it. Every connection below is read-only: values are read from the source, nothing is sent back, no setpoint, recipe, work order or other record is changed in a PLC, MES or CMMS.",
  generated_at: "2026-12-01T09:00:00Z",
  connections: [{ connection_id: "c-sample", plant: "Lakeside Bottling (sample)", line: "Line 3", kind: "opcua", endpoint: "opc.tcp://10.0.0.5:4840",
    status: "on", direction: "read", signals_read: 2, reads_truncated: false,
    reads: [{ address: "ns=2;s=Filler.Run", role: "run_state", machine: "Filler 1" }, { address: "ns=2;s=Filler.Good", role: "good_count", machine: "Filler 1" }] }],
};
