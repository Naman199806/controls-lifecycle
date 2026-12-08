/** Pure helpers for the robot section: file types, summary line, severity tones, program ordering. */
import type { RobotAlarm, RobotController, RobotProgram, RobotSection } from "./types";

/** File types the machine ingest reads as robot exports (plus an alarm-log .csv, detected by its header). */
export const ROBOT_FILE_ACCEPT = ".ls,.dg,.mod,.modx,.sys,.xml,.csv";
const ROBOT_EXT = [".ls", ".dg", ".mod", ".modx", ".sys"];

export function isRobotFile(name: string): boolean {
  const lower = name.toLowerCase();
  return ROBOT_EXT.some((e) => lower.endsWith(e));
}

export const EMPTY_SECTION: RobotSection = {
  controllers: [], programs: [], io: [], io_count: 0, called_routines: [], missing_routines: [], tools: [],
  work_objects: [], last_alarms: [], alarm_count: 0, alarms_by_severity: {}, documents: [],
};

export function isEmpty(s: RobotSection): boolean {
  return s.documents.length === 0;
}

export function controllerLabel(c: RobotController): string {
  return [c.vendor, c.controller_model].filter(Boolean).join(" ") || "Controller";
}

export type SeverityTone = "danger" | "accent" | "info" | "neutral";

export function severityTone(severity: string): SeverityTone {
  if (severity === "fault") return "danger";
  if (severity === "warning") return "accent";
  if (severity === "info") return "info";
  return "neutral";
}

export function severityLabel(severity: string): string {
  return ({ fault: "Fault", warning: "Warning", info: "Info" } as Record<string, string>)[severity] ?? "Unknown";
}

export function faultCount(s: RobotSection): number {
  return s.alarms_by_severity?.fault ?? 0;
}

/** Main programs first (FANUC programs, RAPID `main`), then by name; traps and functions last. */
export function orderPrograms(programs: RobotProgram[]): RobotProgram[] {
  const rank = (p: RobotProgram) => (p.name.toLowerCase() === "main" ? 0 : p.kind === "program" || p.kind === "procedure" ? 1 : 2);
  return [...programs].sort((a, b) => rank(a) - rank(b) || a.vendor.localeCompare(b.vendor) || a.name.localeCompare(b.name, "en", { sensitivity: "base" }));
}

export function kindLabel(kind: string): string {
  return ({ program: "Program", procedure: "Procedure", function: "Function", trap: "Trap" } as Record<string, string>)[kind] ?? kind;
}

export function fmtAlarmTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC";
}

/** "3 faults, 1 warning" for the alarm summary line. */
export function alarmSummary(s: RobotSection): string {
  const parts: string[] = [];
  for (const [k, one, many] of [["fault", "fault", "faults"], ["warning", "warning", "warnings"], ["info", "info", "info"]] as const) {
    const n = s.alarms_by_severity?.[k] ?? 0;
    if (n) parts.push(`${n} ${n === 1 ? one : many}`);
  }
  return parts.join(", ") || "none";
}

export function latestAlarm(s: RobotSection): RobotAlarm | null {
  return s.last_alarms[0] ?? null;
}
