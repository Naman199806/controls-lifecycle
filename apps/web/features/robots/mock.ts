/** Synthetic robot section for mock mode (no API): a FANUC palletizing cell. Not customer data. */
import type { Machine } from "@/lib/types";
import { EMPTY_SECTION } from "./logic";
import type { RobotSection } from "./types";

const ROBOT_CATEGORIES = new Set(["robot_cell", "material_handling"]);

export function isRobotMachine(m: Machine): boolean {
  return ROBOT_CATEGORIES.has(String((m as { category?: unknown }).category ?? ""));
}

export const SAMPLE_ROBOT: RobotSection = {
  controllers: [{ vendor: "FANUC", robot_name: "PAL_R1", controller_model: "R-30iB Plus", robot_model: "R-2000iC/165F", software_version: "V9.30P/18", file: "SUMMARY.DG" }],
  programs: [
    { vendor: "FANUC", name: "PALLET_MAIN", kind: "program", module: null, comment: "Palletizing cycle", line_count: 42, motion_count: 6, io_count: 4, calls: ["PICK_CASE", "PLACE_LAYER"], file: "PALLET_MAIN.LS" },
    { vendor: "FANUC", name: "PICK_CASE", kind: "program", module: null, comment: "Pick from infeed", line_count: 16, motion_count: 3, io_count: 5, calls: ["CHECK_CASE"], file: "PICK_CASE.LS" },
    { vendor: "FANUC", name: "PLACE_LAYER", kind: "program", module: null, comment: "Place by pattern", line_count: 28, motion_count: 5, io_count: 3, calls: [], file: "PLACE_LAYER.LS" },
  ],
  io: [],
  io_count: 9,
  called_routines: ["CHECK_CASE", "PICK_CASE", "PLACE_LAYER"],
  missing_routines: ["CHECK_CASE"],
  tools: [], work_objects: [],
  last_alarms: [
    { code: "SRVO-062", text: "BZAL alarm (Group:1 Axis:2)", occurred_at: "2026-12-02T06:30:00Z", severity: "fault", raw_severity: "SERVO" },
    { code: "INTP-105", text: "Run request failed", occurred_at: "2026-12-01T14:02:11Z", severity: "warning", raw_severity: "WARN" },
    { code: "MOTN-017", text: "Limit error (G:1^2 A:1 Hex)", occurred_at: "2026-11-30T08:15:40Z", severity: "fault", raw_severity: "STOP" },
  ],
  alarm_count: 14,
  alarms_by_severity: { fault: 9, warning: 5 },
  documents: [
    { id: "00000000-0000-0000-0000-0000000000d1", kind: "robot_alarm_csv", filename: "alarm_history.csv", created_at: "2026-12-03T09:00:00Z" },
    { id: "00000000-0000-0000-0000-0000000000d2", kind: "fanuc_ls", filename: "PALLET_MAIN.LS", created_at: "2026-12-03T08:58:00Z" },
    { id: "00000000-0000-0000-0000-0000000000d3", kind: "fanuc_ls", filename: "SUMMARY.DG", created_at: "2026-12-03T08:57:00Z" },
  ],
};

export function mockRobotSection(m: Machine): RobotSection {
  return isRobotMachine(m) ? SAMPLE_ROBOT : EMPTY_SECTION;
}
