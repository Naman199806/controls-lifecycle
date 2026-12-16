/** Pure helpers for the manager views (brief 226). Groups are in name order: people are never ranked. */
import type { GoalCounts, TeamProject } from "./types";

export type GroupBy = "person" | "department" | "line" | "goal";
export const GROUP_LABEL: Record<GroupBy, string> = { person: "Person", department: "Department", line: "Line", goal: "Goal" };
export const HEALTH_TEXT: Record<string, string> = { on_track: "On track", at_risk: "At risk", off_track: "Off track" };
export const HEALTH_COLUMNS: [string, string][] = [["off_track", "Off track"], ["at_risk", "At risk"], ["on_track", "On track"], ["", "No update"]];
export const LEVEL_LABEL: Record<string, string> = { director: "Director", manager: "Manager", lead: "Lead", individual: "Individual" };

export interface ProjectGroup { key: string; label: string; items: TeamProject[] }

export function groupProjects(projects: TeamProject[], by: GroupBy): ProjectGroup[] {
  const groups = new Map<string, ProjectGroup>();
  const add = (key: string, label: string, p: TeamProject) => {
    const g = groups.get(key) ?? { key, label, items: [] };
    g.items.push(p);
    groups.set(key, g);
  };
  for (const p of projects) {
    if (by === "person") add(p.owner_id, p.owner_name, p);
    else if (by === "department") add(p.department ?? "", p.department ?? "No department", p);
    else if (by === "line") add(p.line_id, p.line_name, p);
    else if (p.goals.length === 0) add("", "No goal", p);
    else for (const g of p.goals) add(g.id, g.title, p);
  }
  return [...groups.values()].sort((a, b) => Number(a.key === "") - Number(b.key === "") || a.label.localeCompare(b.label));
}

export function goalsText(g: GoalCounts): string {
  const total = g.on_track + g.at_risk + g.off_track;
  return total === 0 ? "No goals" : `${g.on_track} on track, ${g.at_risk} at risk, ${g.off_track} off track`;
}

export function kpiText(k: { name: string; value: number | null; unit: string; status: string }): string {
  if (k.value == null || k.status === "no_data") return `${k.name}: no data yet`;
  const unit = k.unit === "%" ? "%" : k.unit ? ` ${k.unit}` : "";
  return `${k.name} ${Math.round(k.value * 100) / 100}${unit}${k.status === "partial" ? " (partial)" : ""}`;
}

export const dateText = (d: string | null | undefined): string => (d ? d.slice(0, 10) : "None");
