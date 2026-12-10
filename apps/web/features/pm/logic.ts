/** Pure helpers for the PM optimiser screen (unit-tested). No rule lives here: actions, intervals, RPN and action
 *  priority all come from rules.reliability / rules.pfmea on the API; this only orders and words them. */
import type { AP, LinePm, PfmeaItem, PmAction, PmRecommendation, PmTask, TaskKind } from "./types";

export type PmView = "recommendations" | "tasks" | "pfmea" | "audit";
export const PM_VIEWS: { key: PmView; label: string }[] = [
  { key: "recommendations", label: "Recommendations" },
  { key: "tasks", label: "PM tasks" },
  { key: "pfmea", label: "PFMEA" },
  { key: "audit", label: "Audit" },
];

export function pmView(v: string | null | undefined): PmView {
  return v === "tasks" || v === "pfmea" || v === "audit" ? v : "recommendations";
}

export const ACTION_LABEL: Record<PmAction, string> = {
  shorten: "Shorten", extend: "Extend", add: "Add task", remove: "Remove", keep: "Keep",
};
export type Tone = "neutral" | "accent" | "success" | "danger" | "info";
export const ACTION_TONE: Record<PmAction, Tone> = {
  shorten: "danger", add: "accent", remove: "info", extend: "success", keep: "neutral",
};
const ACTION_RANK: Record<PmAction, number> = { shorten: 0, add: 1, remove: 2, extend: 3, keep: 4 };

/** Open decisions first (proposed), changes before "keep", data-backed before "not enough data", then by machine. */
export function sortRecommendations(items: PmRecommendation[]): PmRecommendation[] {
  return [...items].sort((a, b) =>
    Number(a.status !== "proposed") - Number(b.status !== "proposed")
    || Number(a.data_status !== "ok") - Number(b.data_status !== "ok")
    || ACTION_RANK[a.action] - ACTION_RANK[b.action]
    || (a.machine_name ?? "").localeCompare(b.machine_name ?? "")
    || a.title.localeCompare(b.title));
}

export function changeCount(items: PmRecommendation[]): number {
  return items.filter((r) => r.status === "proposed" && r.action !== "keep").length;
}

export function interval(days: number | null | undefined, hours?: number | null): string {
  if (days) return days === 1 ? "every day" : days % 7 === 0 && days < 70 ? `every ${days / 7} wk` : `every ${days} d`;
  if (hours) return `every ${hours.toLocaleString("en-US")} op. h`;
  return "no interval";
}

export function intervalChange(r: PmRecommendation): string {
  if (r.action === "add") return r.proposed_interval_days ? `new, ${interval(r.proposed_interval_days)}` : "new, interval from the manual";
  if (r.action === "remove") return `${interval(r.current_interval_days)} → remove`;
  if (r.proposed_interval_days && r.proposed_interval_days !== r.current_interval_days)
    return `${interval(r.current_interval_days)} → ${interval(r.proposed_interval_days)}`;
  return interval(r.current_interval_days);
}

export function hours(h: number | null | undefined): string {
  if (h == null) return "—";
  return h >= 48 ? `${Math.round(h / 24).toLocaleString("en-US")} d` : `${Math.round(h)} h`;
}

export const PATTERN_LABEL: Record<string, string> = {
  wear_out: "Wear-out", random: "Random", early_life: "Early-life", unknown: "Not enough data",
};

export const KIND_LABEL: Record<TaskKind, string> = {
  inspection: "Inspection", lubrication: "Lubrication", cleaning: "Cleaning", adjustment: "Adjustment",
  calibration: "Calibration", condition_check: "Condition check", replacement: "Replacement", overhaul: "Overhaul",
  other: "Other",
};

export const SOURCE_LABEL: Record<PmTask["source"], string> = {
  cmms: "CMMS sync", csv: "CSV", manual_ai: "Manual (AI)", person: "Added here",
};

export function tasksByStatus(tasks: PmTask[]): { suggested: PmTask[]; active: PmTask[]; other: PmTask[] } {
  const by = (a: PmTask, b: PmTask) => (a.machine_name ?? "").localeCompare(b.machine_name ?? "") || a.title.localeCompare(b.title);
  return {
    suggested: tasks.filter((t) => t.status === "suggested").sort(by),
    active: tasks.filter((t) => t.status === "active").sort(by),
    other: tasks.filter((t) => t.status === "rejected" || t.status === "retired").sort(by),
  };
}

export const AP_TONE: Record<AP, Tone> = { H: "danger", M: "accent", L: "success" };
export const AP_LABEL: Record<AP, string> = { H: "High", M: "Medium", L: "Low" };
const AP_RANK: Record<string, number> = { H: 0, M: 1, L: 2 };

/** High priority first, unscored next (they need a rating), then by RPN. */
export function sortPfmea(items: PfmeaItem[]): PfmeaItem[] {
  const rank = (i: PfmeaItem) => (i.score.action_priority ? AP_RANK[i.score.action_priority] : 1.5);
  return [...items].sort((a, b) => rank(a) - rank(b) || (b.score.rpn ?? 0) - (a.score.rpn ?? 0)
    || a.row.failure_mode.localeCompare(b.row.failure_mode));
}

export function lineTiles(o: LinePm): { label: string; value: number; hint: string; tone?: "danger" | "accent" }[] {
  const c = o.counts;
  return [
    { label: "Open recommendations", value: c.proposed ?? 0, hint: "Waiting for a person", tone: (c.proposed ?? 0) > 0 ? "accent" : undefined },
    { label: "Accepted, not exported", value: c.accepted_not_exported ?? 0, hint: "Goes out in the CMMS CSV" },
    { label: "PM tasks", value: c.tasks ?? 0, hint: `${c.suggested_tasks ?? 0} suggested from manuals` },
    { label: "PFMEA high priority", value: o.pfmea_by_priority.H ?? 0, hint: `${c.pfmea_rows ?? 0} rows, ${c.pfmea_approved ?? 0} approved`,
      tone: (o.pfmea_by_priority.H ?? 0) > 0 ? "danger" : undefined },
  ];
}

/** "1-10" rating input: empty is null, anything else must be a whole number 1..10. */
export function parseRating(v: string): number | null | "invalid" {
  const t = v.trim();
  if (!t) return null;
  const n = Number(t);
  return Number.isInteger(n) && n >= 1 && n <= 10 ? n : "invalid";
}
