/** Pure view logic for goals: the cascade tree, labels and the cascade sentence (the API's rules.goals decides the
 *  status; this file only shows it). */
import type { Cascade, Goal } from "./types";

export interface Node { goal: Goal; depth: number; children: number }

const RANK = { company: 0, plant: 1, department: 2, team: 3, person: 4 } as const;

/** Depth-first rows from the top down. A goal whose parent the viewer cannot see starts its own branch. */
export function buildTree(goals: Goal[]): Node[] {
  const ids = new Set(goals.map((g) => g.id));
  const kids = new Map<string, Goal[]>();
  for (const g of goals) {
    const key = g.parent_goal_id && ids.has(g.parent_goal_id) ? g.parent_goal_id : "";
    kids.set(key, [...(kids.get(key) ?? []), g]);
  }
  const order = (a: Goal, b: Goal) => RANK[a.owner_kind] - RANK[b.owner_kind] || a.owner_name.localeCompare(b.owner_name) || a.title.localeCompare(b.title);
  const out: Node[] = [];
  const walk = (parent: string, depth: number) => {
    for (const g of [...(kids.get(parent) ?? [])].sort(order)) {
      out.push({ goal: g, depth, children: kids.get(g.id)?.length ?? 0 });
      if (depth < 12) walk(g.id, depth + 1);
    }
  };
  walk("", 0);
  return out;
}

export type Tone = "success" | "accent" | "danger" | "neutral" | "info";

/** The words and colour for a goal. Colour never carries the meaning alone. */
export function statusBadge(g: Pick<Goal, "status" | "agreement" | "has_data">): { label: string; tone: Tone } {
  if (g.agreement === "sent_back") return { label: "Sent back", tone: "info" };
  if (g.status === "proposed") return { label: "Waiting to be agreed", tone: "info" };
  if (!g.has_data) return { label: "No data yet", tone: "neutral" };
  if (g.status === "on_track") return { label: "On track", tone: "success" };
  if (g.status === "at_risk") return { label: "At risk", tone: "accent" };
  return { label: "Off track", tone: "danger" };
}

export const HEALTH_LABEL = { on_track: "On track", at_risk: "At risk", off_track: "Off track" } as const;

export const amount = (v: number, unit: string) => `${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}${unit ? (unit === "%" ? "%" : ` ${unit}`) : ""}`;

/** "1,000 min to 900 min by 2027-03-31"; a milestone goal has no numbers to show. */
export function targetLine(g: Pick<Goal, "kpi_key" | "baseline" | "target" | "unit" | "due">): string {
  return g.kpi_key ? `${amount(g.baseline, g.unit)} to ${amount(g.target, g.unit)} by ${g.due}` : `Milestone, due ${g.due}`;
}

export function trendLine(g: Pick<Goal, "kpi_key" | "projected" | "has_data" | "unit">): string {
  if (!g.has_data || g.projected == null) return "No data yet";
  return g.kpi_key ? `Trend reaches ${amount(g.projected, g.unit)}` : `${Math.round(g.projected * 100)}% of milestones done`;
}

const ADDITIVE = new Set(["downtime_minutes", "cost_of_downtime", "verified_minutes_recovered", "verified_savings", "cost_of_poor_quality", "backlog", "stops"]);

/** The same sentence rules.goals.cascade_check writes, for the offline sample. */
export function sampleCascade(parent: Goal, children: Goal[]): Cascade {
  const same = children.filter((c) => c.kpi_key === parent.kpi_key);
  if (parent.kpi_key && ADDITIVE.has(parent.kpi_key)) {
    const total = same.reduce((n, c) => n + c.target, 0);
    const gap = same.length ? Math.max(parent.direction === "down" ? total - parent.target : parent.target - total, 0) : 0;
    return { rule: "sum", ok: same.length > 0 && !gap, total, gap,
      message: gap ? `Children add up to ${total}; ${gap} short of the ${parent.target} target.` : `Children add up to ${total}, which covers the ${parent.target} target.` };
  }
  return { rule: "support", ok: children.length > 0, total: null, gap: 0, message: "All child goals support the target." };
}
