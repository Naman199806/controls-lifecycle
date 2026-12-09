/** Pure helpers for the projects screens (brief 124). No numbers are invented here: results come from the API. */
import type { ImpactLabel, Kind, Kpi, Link, LinkKind, Milestone, Payback, Project, Status } from "./types";

export const KINDS: Kind[] = ["quick_fix", "improvement", "retrofit", "capex", "npi"];
export const KIND_LABEL: Record<Kind, string> = {
  quick_fix: "Quick fix", improvement: "Improvement", retrofit: "Retrofit", capex: "Capex", npi: "New product (NPI)",
};
export const STATUSES: Status[] = ["idea", "planned", "in_progress", "done", "dropped"];
export const STATUS_LABEL: Record<Status, string> = {
  idea: "Idea", planned: "Planned", in_progress: "In progress", done: "Done", dropped: "Dropped",
};
export const KPIS: Kpi[] = ["oee", "availability", "performance", "quality"];
export const KPI_LABEL: Record<Kpi, string> = { oee: "OEE", availability: "Availability", performance: "Performance", quality: "Quality" };
export const LINK_LABEL: Record<LinkKind, string> = {
  improvement_proposal: "Improvement proposal", roadmap_scenario: "Roadmap scenario", workspace_item: "Workspace draft",
};
export const LABEL_TEXT: Record<ImpactLabel, string> = {
  improved: "Improved", no_change: "No change", worse: "Worse", not_enough_data: "Not enough data",
};
export const LABEL_TONE: Record<ImpactLabel, "success" | "neutral" | "danger" | "info"> = {
  improved: "success", no_change: "neutral", worse: "danger", not_enough_data: "info",
};
export const STATUS_TONE: Record<Status, "neutral" | "info" | "accent" | "success"> = {
  idea: "neutral", planned: "info", in_progress: "accent", done: "success", dropped: "neutral",
};

export function money(v: number | null | undefined): string {
  return v == null ? "n/a" : v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}
export function pct(v: number | null | undefined): string { return v == null ? "n/a" : `${v.toFixed(1)}%`; }
export function points(v: number | null | undefined): string { return v == null ? "n/a" : `${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(1)}`; }

/** "$18,500 of $22,000" or "no budget set". Over budget is named in words, not only by colour. */
export function budgetLine(p: Pick<Project, "budget" | "actual_cost" | "over_budget">): string {
  if (p.budget == null && p.actual_cost == null) return "No budget set";
  if (p.budget == null) return `${money(p.actual_cost)} spent`;
  const spent = p.actual_cost == null ? "nothing spent yet" : `${money(p.actual_cost)} spent`;
  return `${spent} of ${money(p.budget)}${p.over_budget ? " (over budget)" : ""}`;
}

export function targetLine(p: Pick<Project, "kpi" | "kpi_baseline" | "kpi_target">): string {
  const k = KPI_LABEL[p.kpi];
  if (p.kpi_target == null) return `${k}, no target`;
  return `${k} ${p.kpi_baseline == null ? "" : `${pct(p.kpi_baseline)} to `}${pct(p.kpi_target)}`;
}

export function dueLabel(p: Pick<Project, "due_date" | "overdue" | "status">): string {
  if (!p.due_date) return "No due date";
  return p.overdue ? `${p.due_date} (overdue)` : p.due_date;
}

export function paybackLine(pb: Payback): string {
  switch (pb.status) {
    case "ok": return pb.payback_months == null ? "Pays back" : `Pays back in ${pb.payback_months.toFixed(1)} months`;
    default: return pb.message;
  }
}

/** Milestones on one axis: position 0..100 between the first and last date (a single milestone sits at the start). */
export function timelinePositions(ms: Milestone[]): { id: string; at: number }[] {
  const t = (d: string) => Date.parse(`${d}T00:00:00Z`);
  const sorted = [...ms].sort((a, b) => t(a.due_date) - t(b.due_date) || a.id.localeCompare(b.id));
  if (sorted.length === 0) return [];
  const lo = t(sorted[0].due_date), hi = t(sorted[sorted.length - 1].due_date);
  return sorted.map((m) => ({ id: m.id, at: hi === lo ? 0 : Math.round(((t(m.due_date) - lo) / (hi - lo)) * 100) }));
}

export function milestoneState(m: Milestone): string {
  return m.done_on ? `done ${m.done_on}` : m.overdue ? "overdue" : "open";
}

export function groupLinks(links: Link[]): Record<LinkKind, Link[]> {
  const out: Record<LinkKind, Link[]> = { improvement_proposal: [], roadmap_scenario: [], workspace_item: [] };
  for (const l of links) out[l.kind].push(l);
  return out;
}

/** Number field text -> number | null (empty = clear); NaN or negatives are reported as undefined (invalid). */
export function parseAmount(text: string): number | null | undefined {
  const t = text.trim().replace(/[$,\s]/g, "");
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) && n >= 0 ? n : undefined;
}
