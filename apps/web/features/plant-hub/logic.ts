/** Pure view logic of the hubs (brief 234). No figure is computed here: line numbers are 219's, KPIs 224's, goal
 *  status 225's. This only joins and filters them, along both trees. */
import type { Goal } from "../goals/types";
import type { PositionView } from "../org/types";
import type { LineRow, Losses } from "../rollup/types";
import type { DepartmentRollup } from "../my-team/types";
import type { CanOpen } from "./access";
import type { HubDepartment, HubLine, HubOwner } from "./types";

export const TABS = [
  { key: "overview", label: "Overview", page: "plant" },
  { key: "lines", label: "Lines", page: "plant" },
  { key: "departments", label: "Departments", page: "department" },
  { key: "goals", label: "Goals", page: "goals" },
  { key: "people", label: "People", page: "org" },
  { key: "health", label: "Health", page: "data-health" },
] as const;

export const DEPARTMENT_TABS = [
  { key: "overview", label: "Overview", page: "department" },
  { key: "lines", label: "Lines", page: "plant" },
  { key: "queue", label: "Queue", page: "department-queue" },
  { key: "goals", label: "Goals", page: "goals" },
  { key: "people", label: "People", page: "org" },
] as const;

export type TabDef = { key: string; label: string; page: string };

export const visibleTabs = <T extends TabDef>(tabs: readonly T[], canOpen: CanOpen): T[] => tabs.filter((t) => canOpen(t.page));

/** The asked tab when it is one you may see, else the first. */
export const pickTab = (tabs: readonly TabDef[], asked: string | null): string =>
  tabs.find((t) => t.key === asked)?.key ?? tabs[0]?.key ?? "overview";

export const plantHref = (id: string, tab = "overview") => `/plant/${encodeURIComponent(id)}${tab === "overview" ? "" : `?tab=${tab}`}`;
export const lineHref = (id: string) => `/lines/${encodeURIComponent(id)}`;
export const machineHref = (id: string) => `/machines/${encodeURIComponent(id)}`;
export const departmentHref = (id: string, tab = "overview", plant?: string) => {
  const q = [tab === "overview" ? "" : `tab=${tab}`, plant ? `plant=${encodeURIComponent(plant)}` : ""].filter(Boolean).join("&");
  return `/departments/${encodeURIComponent(id)}${q ? `?${q}` : ""}`;
};
/** A person's scorecard: your own, or the 1:1 page of someone under you (226). */
export const scorecardHref = (userId: string, me: string) => (userId === me ? "/me/scorecard" : `/team/${encodeURIComponent(userId)}`);

/** The link on an owner's name, or null when the viewer may not open them (223 can_see, decided by the server). */
export const ownerHref = (o: Pick<HubOwner, "user_id" | "can_open">, me: string) => (o.can_open ? scorecardHref(o.user_id, me) : null);

export interface LineCard { line: HubLine; row: LineRow | null; topLoss: { label: string; minutes: number } | null }

export function biggestLossOf(lineId: string, losses: Losses | null | undefined): LineCard["topLoss"] {
  let top: LineCard["topLoss"] = null;
  for (const loss of losses?.big_losses ?? []) {
    const mine = loss.lines.find((l) => l.line_id === lineId);
    if (mine && (!top || mine.minutes > top.minutes)) top = { label: loss.label, minutes: mine.minutes };
  }
  return top;
}

/** One card per line, in name order, with 219's row for it untouched (null when the viewer has no numbers for it). */
export function lineCards(lines: readonly HubLine[], rows: readonly LineRow[], losses?: Losses | null): LineCard[] {
  const byId = new Map(rows.map((r) => [r.line_id, r]));
  return [...lines].sort((a, b) => a.name.localeCompare(b.name))
    .map((line) => ({ line, row: byId.get(line.line_id) ?? null, topLoss: biggestLossOf(line.line_id, losses) }));
}

export const topLosses = (losses: Losses, n = 3): Losses =>
  ({ ...losses, big_losses: losses.big_losses.slice(0, n), reasons: losses.reasons.slice(0, n) });

export const departmentsAtRisk = <T extends Pick<DepartmentRollup, "goals" | "slips">>(all: readonly T[]): T[] =>
  all.filter((d) => d.goals.at_risk + d.goals.off_track + d.slips > 0);

export const findDepartment = (all: readonly HubDepartment[], idOrKey: string): HubDepartment | undefined =>
  all.find((d) => d.id === idOrKey || d.key === idOrKey);

export const linesOf = (lines: readonly HubLine[], department: HubDepartment): HubLine[] =>
  lines.filter((l) => department.line_ids.includes(l.line_id));

/** The goals owned by these owners and everything cascaded from them. */
export function goalsUnder(goals: readonly Goal[], ownerIds: readonly string[]): Goal[] {
  const owners = new Set(ownerIds);
  const kept = new Set(goals.filter((g) => owners.has(g.owner_id)).map((g) => g.id));
  for (let grew = true; grew;) {
    grew = false;
    for (const g of goals) {
      if (!kept.has(g.id) && g.parent_goal_id && kept.has(g.parent_goal_id)) { kept.add(g.id); grew = true; }
    }
  }
  return goals.filter((g) => kept.has(g.id));
}

/** The part of the org tree the filter keeps; someone whose manager is outside it starts their own branch. */
export function peopleWhere(positions: readonly PositionView[], keep: (p: PositionView) => boolean): PositionView[] {
  const kept = positions.filter(keep);
  const ids = new Set(kept.map((p) => p.id));
  return kept.map((p) => (p.reports_to_position_id && !ids.has(p.reports_to_position_id) ? { ...p, reports_to_position_id: null } : p));
}
