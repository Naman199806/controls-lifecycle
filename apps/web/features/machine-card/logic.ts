/** Wording and merging for the machine card (brief 309). The server decides what each role gets; nothing here does. */
import type { MachineSummary, SectionKey } from "./types";

/** Most urgent first: what is wrong and what to do, then the rest. */
export const SECTION_ORDER: readonly SectionKey[] = [
  "stop", "what_to_do", "live", "alarms", "maintenance", "spares", "data_points", "controls", "documents",
  "process", "oee_trend", "losses", "identity",
];

export const SECTION_TITLES: Record<SectionKey, string> = {
  identity: "Identity", live: "Live", stop: "Current stop", what_to_do: "What to do", data_points: "Data points",
  alarms: "Alarms", controls: "Controls", maintenance: "Maintenance", spares: "Critical spares",
  documents: "Documents", process: "Process against spec", oee_trend: "OEE, last 7 days", losses: "Top losses, last 7 days",
};

export function ageLabel(seconds: number | null | undefined): string {
  if (seconds == null) return "age unknown";
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min old`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)} h old`;
  const days = Math.floor(seconds / 86_400);
  return `${days} ${days === 1 ? "day" : "days"} old`;
}

export function pct(value: number | null | undefined): string {
  return value == null ? "no data" : `${Math.round(value * 100)}%`;
}

/** The second call adds the slow sections to the first answer. */
export function merge(first: MachineSummary, later: MachineSummary): MachineSummary {
  return { ...first, sections: { ...first.sections, ...later.sections }, later: [] };
}

/** The sections that came, in reading order; "What to do" only while there is a stop. */
export function shown(summary: MachineSummary): SectionKey[] {
  const s = summary.sections;
  return SECTION_ORDER.filter((key) => {
    if (!s[key]) return false;
    if (key === "stop" || key === "what_to_do") return s.stop ? s.stop.active : true;
    return true;
  });
}

/** Local midnight, so "today" is the plant's day. */
export function dayStart(now: Date): string {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate()).toISOString();
}
