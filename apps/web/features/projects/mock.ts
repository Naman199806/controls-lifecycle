/** Offline stand-in for the projects API (no API configured), so the screens can be seen. It does NOT measure
 *  anything: marking a project done returns a fixed sample result that says it is sample data. On the real app
 *  rules.project_impact computes the result from the line's MES data. */
import { DEMO_PROJECT_IMPACT } from "../impact/demo";
import type {
  Impact, Link, Linkable, LinkKind, Milestone, Project, ProjectDetail, ProjectIn, ProjectList, Result, Status, Update,
} from "./types";

const NOW = "2026-12-08T09:00:00Z";
const TODAY = "2026-12-08";
const PLANT = "plant-akron";
const LINES: Record<string, string> = { "line-a1": "Filler line 1", "line-a2": "Labeller line 2" };
let seq = 100;
const uid = (p: string) => `${p}-${++seq}`;

interface Row extends Project { links: Link[]; milestones: Milestone[]; updates: Update[]; result: Result | null }
let rows: Row[] | null = null;

function sampleImpact(kpiLabel: string): Impact {
  const side = (start: string, end: string, value: number) => ({
    start, end, production_days: 20, value, planned_production_minutes: 9600, planned_downtime_minutes: 0, periods: 20,
  });
  return {
    kpi: "oee", kpi_label: kpiLabel, label: "improved", headline: `improved, +3.1 ${kpiLabel} points`, delta_points: 3.1,
    threshold_points: 0.7, confidence: "high", reason: null, before: side("2026-10-12", "2026-11-09", 70),
    after: side("2026-11-09", "2026-12-07", 73.1), shifts: ["A"], warnings: [], target_reached: true,
    formula: {
      before: "Before: OEE 70.0% over 20 production days (2026-10-12 to 2026-11-09)",
      after: "After: OEE 73.1% over 20 production days (2026-11-09 to 2026-12-07)",
      change: "Change = 73.1% - 70.0% = +3.1 points; noise band = max(0.5, 2 x 0.33) = 0.70 points",
    },
    data_sources: ["Sample data (offline)"], calculator_version: "project-impact-1",
    source: "Sample data: the API computes this from the line's MES data (ISO 22400-2 definitions).",
  };
}
function sampleResult(cost: number | null): Result {
  const impact = sampleImpact("OEE");
  const perYear = 38_800;
  const ok = cost != null;
  return {
    impact, label: "Rules and your MES data · deterministic · a person decides", downtime: DEMO_PROJECT_IMPACT,
    payback: ok ? {
      status: "ok", message: "Payback from the measured change.", actual_cost: cost, downtime_cost_per_hour: 600,
      minutes_gained_per_day: 14.9, value_per_day: 149, production_days_per_year: 260.7, value_per_year: perYear,
      payback_months: Math.round((cost / perYear) * 12 * 100) / 100,
      formula: `+3.1 points x 480 planned min/day = 14.9 min/day gained; x 600/h = 149/day; x 261 production days/year = ${perYear.toLocaleString("en-US")}/year`,
    } : { status: "needs_cost", message: "Enter the actual cost to see the payback.", actual_cost: null, downtime_cost_per_hour: 600,
      minutes_gained_per_day: null, value_per_day: null, production_days_per_year: null, value_per_year: null, payback_months: null, formula: "" },
  };
}

function seed(): Row[] {
  const base = (o: Partial<Row> & Pick<Row, "id" | "title" | "kind" | "owner_name" | "status">): Row => ({
    line_id: "line-a1", line_name: "Filler line 1", description: "", sponsor: "Olga Novak", start_date: null, due_date: null,
    overdue: false, budget: null, actual_cost: null, over_budget: false, kpi: "oee", kpi_baseline: null, kpi_target: null,
    machine_ids: ["mach-press"], completed_on: null, result_headline: null, created_at: NOW, updated_at: NOW, links: [],
    milestones: [], updates: [], result: null, ...o,
  });
  const done = sampleResult(18500);
  return [
    base({ id: "prj-servo", title: "Servo capper retrofit", kind: "retrofit", owner_name: "Erin Walsh", status: "done",
      start_date: "2026-09-14", due_date: "2026-11-09", budget: 22000, actual_cost: 18500, kpi_baseline: 70, kpi_target: 73,
      completed_on: "2026-11-09", result: done, result_headline: done.impact.headline,
      links: [{ id: "l-1", kind: "improvement_proposal", ref_id: "prop-capper", title: "Servo capper drive", href: "/lines/line-a1/proposals" }],
      milestones: [
        { id: "ms-1", title: "Parts ordered", due_date: "2026-09-25", done_on: "2026-09-24", overdue: false },
        { id: "ms-2", title: "Servo installed", due_date: "2026-11-06", done_on: "2026-11-06", overdue: false },
      ],
      updates: [{ id: "u-1", kind: "status", body: "Marked done on 2026-11-09.", ai_drafted: false, ai_model: null, created_at: NOW }] }),
    base({ id: "prj-guard", title: "Guard door fixture", kind: "quick_fix", owner_name: "Erin Walsh", status: "in_progress",
      due_date: "2026-12-01", overdue: true, budget: 1000, actual_cost: 1200, over_budget: true, kpi: "availability",
      kpi_baseline: 91, kpi_target: 93,
      milestones: [{ id: "ms-3", title: "Fixture machined", due_date: "2026-12-02", done_on: null, overdue: true }] }),
    base({ id: "prj-ret", title: "ControlLogix 5580 migration, line 2", kind: "capex", owner_name: "Ben Okafor", status: "planned",
      line_id: "line-a2", line_name: "Labeller line 2", start_date: "2027-03-01", due_date: "2027-06-30", budget: 140000,
      kpi_baseline: 68, kpi_target: 72, machine_ids: [],
      links: [{ id: "l-2", kind: "roadmap_scenario", ref_id: "sc-1", title: "Approved plan 2027", href: "/lines/line-a2/roadmap" }] }),
  ];
}
const db = () => (rows ??= seed());
const clone = <T,>(v: T): T => structuredClone(v);
const find = (id: string) => db().find((r) => r.id === id) ?? (() => { throw new Error("Project not found"); })();
const flags = (r: Row) => {
  const open = r.status !== "done" && r.status !== "dropped";
  r.overdue = open && !!r.due_date && r.due_date < TODAY;
  r.over_budget = r.budget != null && r.actual_cost != null && r.actual_cost > r.budget;
  r.result_headline = r.result ? r.result.impact.headline : null;
  r.milestones.forEach((m) => { m.overdue = !m.done_on && m.due_date < TODAY; });
  r.updated_at = NOW;
};
const detail = (r: Row): ProjectDetail => { flags(r); return { ...clone(r), downtime_cost_per_hour: 600 }; };
const summary = (r: Row): Project => { flags(r); const { links, milestones, updates, result, ...p } = clone(r); void links; void milestones; void updates; void result; return p; };

function totals(list: Row[]) {
  const by_status: Record<string, number> = {};
  list.forEach((r) => { by_status[r.status] = (by_status[r.status] ?? 0) + 1; });
  return { count: list.length, by_status, budget: list.reduce((a, r) => a + (r.budget ?? 0), 0), actual_cost: list.reduce((a, r) => a + (r.actual_cost ?? 0), 0) };
}
export function mockList(scope: { lineId?: string; plantId?: string }, status?: Status): ProjectList {
  const list = db().filter((r) => (scope.lineId ? r.line_id === scope.lineId : scope.plantId === PLANT));
  return { items: list.filter((r) => !status || r.status === status).map(summary), next_cursor: null, totals: totals(list) };
}
export const mockGet = (id: string) => detail(find(id));

export function mockCreate(lineId: string, b: ProjectIn): ProjectDetail {
  const r: Row = {
    id: uid("prj"), line_id: lineId, line_name: LINES[lineId] ?? "Line", title: b.title, description: b.description ?? "",
    kind: b.kind, owner_name: b.owner_name, sponsor: b.sponsor ?? null, status: b.status ?? "idea", start_date: b.start_date ?? null,
    due_date: b.due_date ?? null, overdue: false, budget: b.budget ?? null, actual_cost: b.actual_cost ?? null, over_budget: false,
    kpi: b.kpi ?? "oee", kpi_baseline: b.kpi_baseline ?? null, kpi_target: b.kpi_target ?? null, machine_ids: b.machine_ids ?? [],
    completed_on: null, result_headline: null, created_at: NOW, updated_at: NOW, links: [], milestones: [], updates: [], result: null,
  };
  db().unshift(r);
  return detail(r);
}
export function mockUpdate(id: string, patch: Partial<ProjectIn>): ProjectDetail {
  const r = find(id);
  Object.assign(r, patch);
  if (r.status === "done" && r.result) r.result = { ...r.result, payback: sampleResult(r.actual_cost).payback };
  return detail(r);
}
export function mockStatus(id: string, status: Status, completedOn?: string, noResultReason?: string): ProjectDetail {
  const r = find(id);
  // Brief 238: with no target there is nothing to measure, so closing needs the written reason.
  const unmeasured = status === "done" && r.kpi_target == null;
  if (unmeasured && (noResultReason ?? "").trim().length < 10) {
    throw Object.assign(new Error("No verified minutes, savings or improvement was measured. To close it, give the reason there is no measurable result (at least 10 characters)."), { status: 409 });
  }
  r.status = status;
  r.completed_on = status === "done" ? completedOn ?? TODAY : null;
  r.result = status === "done" && !unmeasured ? sampleResult(r.actual_cost) : null;
  r.updates.unshift({ id: uid("u"), kind: "status", ai_drafted: false, ai_model: null, created_at: NOW,
    body: status === "done" ? `Marked done on ${r.completed_on}.${unmeasured ? ` No measurable result: ${noResultReason?.trim()}` : ""}` : `Status set to ${status.replace("_", " ")}.` });
  return detail(r);
}
export function mockRecheck(id: string): ProjectDetail {
  const r = find(id);
  if (r.status !== "done") throw new Error("The result check runs on a done project");
  r.result = sampleResult(r.actual_cost);
  return detail(r);
}
export const LINKABLE: Linkable[] = [
  { kind: "improvement_proposal", id: "prop-capper", title: "Servo capper drive" },
  { kind: "improvement_proposal", id: "prop-air", title: "Air pressure sensor on the filler" },
  { kind: "roadmap_scenario", id: "sc-1", title: "Approved plan 2027" },
  { kind: "workspace_item", id: "w-valve14", title: "Valve 14 checks" },
];
export function mockLinkable(): Linkable[] { return clone(LINKABLE); }
export function mockAddLink(id: string, kind: LinkKind, refId: string): ProjectDetail {
  const r = find(id);
  const t = LINKABLE.find((l) => l.kind === kind && l.id === refId);
  if (!t) throw new Error("Linked item not found");
  if (!r.links.some((l) => l.ref_id === refId && l.kind === kind)) r.links.push({ id: uid("l"), kind, ref_id: refId, title: t.title, href: null });
  return detail(r);
}
export function mockRemoveLink(id: string, linkId: string): ProjectDetail {
  const r = find(id);
  r.links = r.links.filter((l) => l.id !== linkId);
  return detail(r);
}
export function mockAddMilestone(id: string, title: string, due: string): ProjectDetail {
  const r = find(id);
  r.milestones.push({ id: uid("ms"), title, due_date: due, done_on: null, overdue: false });
  r.milestones.sort((a, b) => a.due_date.localeCompare(b.due_date));
  return detail(r);
}
export function mockPatchMilestone(milestoneId: string, patch: { done_on?: string | null; title?: string; due_date?: string }): ProjectDetail {
  const r = db().find((x) => x.milestones.some((m) => m.id === milestoneId));
  if (!r) throw new Error("Milestone not found");
  Object.assign(r.milestones.find((m) => m.id === milestoneId)!, patch);
  r.milestones.sort((a, b) => a.due_date.localeCompare(b.due_date));
  return detail(r);
}
export function mockDeleteMilestone(milestoneId: string): ProjectDetail {
  const r = db().find((x) => x.milestones.some((m) => m.id === milestoneId));
  if (!r) throw new Error("Milestone not found");
  r.milestones = r.milestones.filter((m) => m.id !== milestoneId);
  return detail(r);
}
export function mockAddUpdate(id: string, kind: string, body: string, aiDrafted: boolean, aiModel: string | null): ProjectDetail {
  const r = find(id);
  r.updates.unshift({ id: uid("u"), kind, body, ai_drafted: aiDrafted, ai_model: aiModel, created_at: NOW });
  return detail(r);
}
export function mockDelete(id: string): void { rows = db().filter((r) => r.id !== id); }
