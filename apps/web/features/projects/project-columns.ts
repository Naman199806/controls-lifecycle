/** Columns of the projects list, value only (no JSX) so sort, filter and CSV are unit-tested. The view adds the cells. */
import type { Column } from "@/components/ui/data-table";
import type { Health } from "../project-health/rule";
import { HEALTH_LABEL, progressText, type Progress } from "./board-logic";
import type { MilestoneLite } from "./board-types";
import { KIND_LABEL, STATUS_LABEL, budgetLine, dueLabel, targetLine } from "./logic";
import type { Project } from "./types";

/** What the list adds to each project: progress, the next milestone, and why it is flagged at risk (brief 201). */
export interface Info { progress: Progress; next: MilestoneLite | null; risks: string[]; plantWide: boolean }
export interface ProjectContext { info: Record<string, Info>; health: Record<string, Health | undefined>; showLine: boolean }

const HEALTH_RANK = { off_track: 0, at_risk: 1, on_track: 2 } as const;

export function projectColumns(ctx: ProjectContext): Column<Project>[] {
  const next = (p: Project) => { const n = ctx.info[p.id]?.next; return n ? `${n.title}, ${n.due_date}` : ""; };
  const cols: Column<Project>[] = [
    { id: "project", header: "Project", pinned: true, phone: 1, value: (p) => p.title, searchText: (p) => `${KIND_LABEL[p.kind]} ${ctx.info[p.id]?.risks.join(" ") ?? ""}` },
    { id: "line", header: "Line", value: (p) => p.line_name },
    { id: "status", header: "Status", filter: "select", phone: 2, value: (p) => STATUS_LABEL[p.status] },
    { id: "health", header: "Health", filter: "select", value: (p) => { const h = ctx.health[p.id]?.health; return h ? HEALTH_LABEL[h] : "Not judged"; },
      sortValue: (p) => { const h = ctx.health[p.id]?.health; return h ? HEALTH_RANK[h] : 3; } },
    { id: "owner", header: "Owner", value: (p) => p.owner_name },
    { id: "due", header: "Due", phone: 3, value: dueLabel, sortValue: (p) => p.due_date ?? "9999-12-31" },
    { id: "budget", header: "Budget vs actual", value: budgetLine, sortValue: (p) => p.budget ?? 0 },
    { id: "progress", header: "Progress", value: (p) => (ctx.info[p.id] ? progressText(ctx.info[p.id].progress) : "") },
    { id: "next", header: "Next milestone", value: next },
    { id: "target", header: "Target KPI", value: targetLine },
    { id: "result", header: "Result", value: (p) => p.result_headline ?? "Not measured" },
  ];
  return cols.filter((c) => c.id !== "line" || ctx.showLine);
}
