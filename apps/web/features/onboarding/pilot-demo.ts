/** Synthetic sample data for /onboard when no API is configured (screenshots, demos). Not a real plant.
 *  Numbers follow rules.line_health on this data: 3 obsolete parts with no spare, COMMLOSS 3 times (4.5 h) and
 *  a capper torque jam 2 times (3 h) in 90 days, at the $36K an hour benchmark. */
import { DEMO_IMPACT } from "../impact/demo";
import { impactCompare } from "../impact/logic";
import { DOWNTIME_BENCHMARK } from "../../lib/downtime-benchmark";
import type { LineHealth, Onboarding, PilotLayout, ReviewQueue, Tracker } from "./pilot-types";

const COST = DOWNTIME_BENCHMARK.cost_per_hour;
const SOURCE = `${DOWNTIME_BENCHMARK.label}: ${DOWNTIME_BENCHMARK.source}`;

/** Minutes to hours, 2 decimals. */
const hours = (min: number | null | undefined): number => Math.round(((min ?? 0) / 60) * 100) / 100;

const NEVER = "Read-only: we read this file and never write anything back to your systems.";
export const DEMO_LINE_ID = "demo-line-1";

export const DEMO_LAYOUT: PilotLayout = {
  cards: [
    { key: "plc", label: "PLC project", accepts: ".L5X .aml .csv", never_writes: NEVER,
      reads: "Controller, I/O modules, network cards and firmware from the PLC project (.L5X, AutomationML, GX Works CSV)." },
    { key: "robot_hmi", label: "Robot / HMI backups", accepts: ".LS .mod .csv", never_writes: NEVER,
      reads: "Robot programs and alarm logs (FANUC .LS, ABB RAPID) and HMI alarm lists (FactoryTalk, WinCC, Weintek, Pro-face)." },
    { key: "manuals", label: "Manuals", accepts: ".pdf", never_writes: NEVER,
      reads: "OEM manuals (PDF): spare parts lists and fault codes with their page, for a person to confirm." },
    { key: "spares", label: "Spares list", accepts: ".csv .xlsx", never_writes: NEVER,
      reads: "Storeroom list: part number, quantity on hand and bin." },
    { key: "work_orders", label: "CMMS work-order export", accepts: ".csv", never_writes: NEVER,
      reads: "CMMS work-order export (Maximo, SAP PM, Fiix or any CSV): asset, dates, failure code and downtime." },
  ],
  default_cost_per_hour: COST,
  default_cost_source: SOURCE + " Replace it with your plant's own figure.",
  window_days: 90,
  result_kinds: ["parts_found", "stop_avoided", "downtime_reduced", "repeat_fault_fixed", "knowledge_added", "other"],
  units: ["parts", "hours", "faults", "machines", "usd", "count"],
  headline_templates: {},
};

const PILOT = {
  id: "demo-pilot-1", line_id: DEMO_LINE_ID, start_date: "2026-11-02", status: "active" as const,
  goals: ["Find every discontinued part with no spare", "Halve repeat comms faults on the filler"],
  // The same windows and stop log as Results (DEMO_IMPACT), so the two pages never disagree.
  baseline: { downtime_hours: hours(DEMO_IMPACT.baseline.downtime_minutes), mttr_hours: hours(DEMO_IMPACT.baseline.mttr_minutes),
    repeat_faults: DEMO_IMPACT.baseline.repeat_stops, failures: DEMO_IMPACT.baseline.stops,
    since: DEMO_IMPACT.baseline.start, until: DEMO_IMPACT.baseline.end, captured_at: "2026-11-02", source: "stops" },
  cost_per_hour: COST, cost_source: SOURCE, created_at: "2026-11-02T09:00:00Z",
  updated_at: "2026-11-02T09:00:00Z",
};

export const DEMO_ONBOARDING: Onboarding = {
  line_id: DEMO_LINE_ID, line: "Filler line 1", plant_id: "demo-plant", plant: "Akron bottling", machines: 4,
  pilot: PILOT, cost_per_hour: COST, cost_source: PILOT.cost_source, cost_is_default: false, done: 3,
  missing: ["robot_hmi", "manuals"], ready_for_report: true,
  cards: DEMO_LAYOUT.cards.map((c) => ({
    ...c,
    ...({
      plc: { done: true, count: 14, detail: "14 devices from 2 PLC file(s)" },
      robot_hmi: { done: false, count: 0, detail: "0 robot file(s), 0 HMI alarms" },
      manuals: { done: false, count: 0, detail: "0 manual(s) on this line's machines" },
      spares: { done: true, count: 212, detail: "212 storeroom rows in 1 storeroom(s) of the plant" },
      work_orders: { done: true, count: 186, detail: "186 work orders on this line's machines; 7 not matched to any machine yet" },
    } as const)[c.key],
  })),
};

export const DEMO_QUEUE: ReviewQueue = {
  line_id: DEMO_LINE_ID, cost_per_hour: COST,
  items: [
    { kind: "machine", ref: "FL1-CONV-3", label: "FL1-CONV-3", detail: "5 work orders name this asset; match it to a machine",
      count: 5, impact_hours: 3.5, impact_cost: 126000, machine_id: null, target: "work_orders" },
    { kind: "part", ref: "x1", label: "Capper: spare part 6ES7 315-2AG10-0AB0", detail: "Proposed spare part waiting for a person to confirm or reject",
      count: 1, impact_hours: 3, impact_cost: 108000, machine_id: "m-cap", target: "review" },
    { kind: "machine", ref: "LABELLER #2", label: "LABELLER #2", detail: "2 work orders name this asset; match it to a machine",
      count: 2, impact_hours: 0.5, impact_cost: 18000, machine_id: null, target: "work_orders" },
  ],
};

const SRC = "https://example.test/lifecycle/synthetic";
export const DEMO_HEALTH: LineHealth = {
  line_id: DEMO_LINE_ID, line: "Filler line 1", plant: "Akron bottling", as_of: "2026-12-08", cost_per_hour: COST,
  cost_source: PILOT.cost_source, machines: 4,
  obsolete: {
    installed: 4, no_spare: 3, spares_checked: true, unknown: 2,
    rows: [
      { device_id: "d3", machine_id: "m-cap", machine: "Capper", device_name: "CPU", catalog_number: "6ES7 315-2AG10-0AB0",
        lifecycle_status: "discontinued", lifecycle_source: SRC, spares_on_shelf: 0, evidence: ["device:d3"] },
      { device_id: "d1", machine_id: "m-fill", machine: "Filler", device_name: "ENET_1", catalog_number: "1756-ENBT",
        lifecycle_status: "discontinued", lifecycle_source: SRC, spares_on_shelf: 0, evidence: ["device:d1"] },
      { device_id: "d4", machine_id: "m-fill", machine: "Filler", device_name: "VFD_Infeed", catalog_number: "22B-D010N104",
        lifecycle_status: "end_of_life", lifecycle_source: SRC, spares_on_shelf: 0, evidence: ["device:d4"] },
      { device_id: "d2", machine_id: "m-fill", machine: "Filler", device_name: "Filler_Line3", catalog_number: "1756-L61",
        lifecycle_status: "end_of_life", lifecycle_source: SRC, spares_on_shelf: 1, evidence: ["device:d2"] },
    ],
    evidence: ["device:d1", "device:d2", "device:d3", "device:d4"], no_spare_evidence: ["device:d1", "device:d3", "device:d4"],
    unknown_evidence: ["device:d5", "device:d6"],
  },
  faults: {
    window_days: 90, since: "2026-09-09", until: "2026-12-08", failures: 11, total_hours: 7.5, total_cost: 270000,
    evidence: ["work_order:w1", "work_order:w2", "work_order:w3", "work_order:w4", "work_order:w5"],
    rows: [
      { machine_id: "m-fill", machine: "Filler", fault: "COMMLOSS", by: "failure_code", occurrences: 3, hours_lost: 4.5,
        cost: 162000, without_downtime: 0, first_opened: "2026-10-02", last_opened: "2026-11-30",
        evidence: ["work_order:w3", "work_order:w2", "work_order:w1"] },
      { machine_id: "m-cap", machine: "Capper", fault: "torque head jam", by: "description", occurrences: 2, hours_lost: 3,
        cost: 108000, without_downtime: 0, first_opened: "2026-10-20", last_opened: "2026-11-25",
        evidence: ["work_order:w4", "work_order:w5"] },
    ],
  },
  pm_gaps: [{ machine_id: "m-cap", machine: "Capper", failures: 4, hours_lost: 3.75, evidence: ["machine:m-cap", "work_order:w4", "work_order:w5"] }],
  knowledge_gaps: [
    { machine_id: "m-cap", machine: "Capper", missing: ["manual", "fault_codes"], evidence: ["machine:m-cap"] },
    { machine_id: "m-lab", machine: "Labeller", missing: ["fault_codes"], evidence: ["machine:m-lab"] },
  ],
  kpis: { since: DEMO_IMPACT.pilot.start, until: DEMO_IMPACT.pilot.end, failures: DEMO_IMPACT.pilot.stops,
    downtime_hours: hours(DEMO_IMPACT.pilot.downtime_minutes), mttr_hours: hours(DEMO_IMPACT.pilot.mttr_minutes),
    repeat_faults: DEMO_IMPACT.pilot.repeat_stops },
  headline: { template_id: "obsolete_no_spare_and_faults",
    text: "3 discontinued or end-of-life parts with no spare on a line that costs $36K an hour (benchmark), and repeat faults cost 7.5 hours ($270K) in the last 90 days.",
    values: {} },
  missing: ["robot_hmi", "manuals"],
  method: [
    "Obsolete parts are installed devices whose latest lifecycle record says Discontinued or End of Life. Each status shows its source. Unknown means not researched yet; it is listed apart and never counted as safe.",
    "Repeat faults are failure work orders opened in the last 90 days, grouped per machine by failure code, or by description when there is no code; 2 or more is a repeat.",
    "The headline is one of a fixed set of sentences filled with the numbers above. It is never written by an AI.",
  ],
  method_version: "line-health-2026-12",
  labels: { "device:d1": "Filler / ENET_1", "device:d2": "Filler / Filler_Line3", "device:d3": "Capper / CPU",
    "device:d4": "Filler / VFD_Infeed", "work_order:w1": "WO 40311", "work_order:w2": "WO 40177", "work_order:w3": "WO 39820",
    "work_order:w4": "WO 40102", "work_order:w5": "WO 40290", "machine:m-cap": "Capper", "machine:m-lab": "Labeller" },
  pdf_filename: "racklore-line-health-akron-bottling-filler-line-1-2026-12-08.pdf",
  xlsx_filename: "racklore-line-health-akron-bottling-filler-line-1-2026-12-08.xlsx",
};

export const DEMO_TRACKER: Tracker = {
  pilot: PILOT, line: "Filler line 1", plant: "Akron bottling", as_of: "2026-12-08",
  now: DEMO_HEALTH.kpis,
  // rules.impact (brief 140) via its tested mirror: the API builds these rows the same way.
  compare: impactCompare(DEMO_IMPACT),
  impact: DEMO_IMPACT,
  downtime_cost_change: DEMO_IMPACT.dollars_per_month == null ? null : -DEMO_IMPACT.dollars_per_month,
  results: [
    { id: "r1", pilot_id: PILOT.id, kind: "parts_found", value: 3, unit: "parts", summary: "Found 3 discontinued or end-of-life parts with no spare",
      evidence_ids: ["device:d1", "device:d3", "device:d4"], created_at: "2026-11-03T10:00:00Z", confirmed: true,
      confirmed_by: "u1", confirmed_at: "2026-11-03T15:00:00Z" },
    { id: "r2", pilot_id: PILOT.id, kind: "stop_avoided", value: 6, unit: "hours", summary: "Avoided a 6-hour stop: ENBT spare ordered before it failed",
      evidence_ids: ["device:d1"], created_at: "2026-11-20T10:00:00Z", confirmed: false, confirmed_by: null, confirmed_at: null },
  ],
  confirmed: 1, waiting: 1, report_filename: "racklore-pilot-akron-bottling-filler-line-1-2026-12-08.pdf",
};
