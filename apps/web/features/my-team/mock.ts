/** Offline sample of the manager views (brief 226). A made-up plant: you are the plant director. Sample figures only. */
import { ApiError } from "../../lib/api";
import type { Department, DepartmentRollup, GoalCounts, Notes, PersonRow, PlantView, Prep, Rollup, SharedNote, Slip, Team, TeamProject, TeamQuery } from "./types";

const ME = "u-dana";
const PLANT = { id: "plant-akron", name: "Akron Assembly" };

interface Seed {
  id: string; name: string; title: string; level: string; dept: string; manager: string;
  goals: [number, number, number]; kpi?: [string, number | null, string]; risk?: number; overdue?: number; checkin: string | null;
}
const DEPTS: Record<string, string> = { maintenance: "Maintenance and reliability", production: "Production", quality: "Quality" };
const PEOPLE: Seed[] = [
  { id: "u-maria", name: "Maria Santos", title: "Maintenance manager", level: "manager", dept: "maintenance", manager: ME, goals: [1, 1, 0], kpi: ["PM compliance", 86, "%"], checkin: "2026-12-11" },
  { id: "u-leo", name: "Leo Park", title: "Maintenance lead", level: "lead", dept: "maintenance", manager: "u-maria", goals: [0, 0, 1], kpi: ["MTTR", 52, "min"], risk: 1, overdue: 2, checkin: "2026-12-12" },
  { id: "u-ana", name: "Ana Ruiz", title: "Technician", level: "individual", dept: "maintenance", manager: "u-maria", goals: [1, 0, 0], kpi: ["MTBF", null, "h"], checkin: "2026-11-18" },
  { id: "u-tom", name: "Tom Becker", title: "Technician", level: "individual", dept: "maintenance", manager: "u-leo", goals: [1, 0, 0], overdue: 1, checkin: "2026-12-08" },
  { id: "u-priya", name: "Priya Nair", title: "Production manager", level: "manager", dept: "production", manager: ME, goals: [2, 0, 0], kpi: ["OEE", 71.4, "%"], checkin: "2026-12-14" },
  { id: "u-quinn", name: "Quinn Hale", title: "Quality manager", level: "manager", dept: "quality", manager: ME, goals: [0, 1, 0], kpi: ["Scrap", 2.1, "%"], risk: 1, checkin: "2026-12-09" },
];

const counts = (g: [number, number, number]): GoalCounts => ({ on_track: g[0], at_risk: g[1], off_track: g[2] });
const missing = () => new ApiError("NOT_FOUND", "Person not found", 404, null);
const under = (manager: string, all: boolean): Seed[] => {
  const direct = PEOPLE.filter((p) => p.manager === manager);
  return all ? direct.flatMap((p) => [p, ...under(p.id, true)]) : direct;
};
const nameOf = (id: string) => (id === ME ? "Dana Ortiz" : id === "u-wei" ? "Wei Chen" : PEOPLE.find((p) => p.id === id)?.name ?? id);
const byName = (a: { name: string }, b: { name: string }) => a.name.localeCompare(b.name);

function row(p: Seed): PersonRow {
  return {
    user_id: p.id, name: p.name, title: p.title, level: p.level, plant_id: PLANT.id, department: DEPTS[p.dept], department_id: `dept-${p.dept}`,
    reports: under(p.id, false).length, goals: counts(p.goals),
    kpis: p.kpi ? [{ key: p.kpi[0].toLowerCase(), name: p.kpi[0], value: p.kpi[1], unit: p.kpi[2], status: p.kpi[1] == null ? "no_data" : "live",
      feed_hint: p.kpi[1] == null ? "Connect the work order import" : "" }] : [],
    projects_at_risk: p.risk ?? 0, overdue_tickets: p.overdue ?? 0, last_checkin: p.checkin,
  };
}

let weekly = false;

export function mockTeam(q: TeamQuery): Team {
  const manager = q.manager_id ?? ME;
  if (manager !== ME && !PEOPLE.some((p) => p.id === manager)) throw missing();
  const scope = under(manager, q.scope === "all");
  const rows = scope.map(row).filter((r) => (!q.department || r.department_id === q.department) && (!q.plant || r.plant_id === q.plant)
    && (!q.level || r.level === q.level)).sort(byName);
  return {
    manager_id: manager, manager_name: nameOf(manager), scope: q.scope, total: rows.length, rows, next_cursor: null, weekly_note: weekly,
    dotted: manager === ME ? [{ user_id: "u-wei", name: "Wei Chen", target_kind: "line", target_id: "line-a1",
      projects: [{ id: "proj-wei", title: "Filler 1 PLC upgrade" }], overdue_tickets: 0 }] : [],
    departments: [...new Set(scope.map((p) => p.dept))].sort().map((d) => ({ id: `dept-${d}`, name: DEPTS[d] })),
    plants: [PLANT], levels: [...new Set(scope.map((p) => p.level))].sort(),
  };
}

const SLIPS: Slip[] = [
  { user_id: "u-leo", name: "Leo Park", department: DEPTS.maintenance, kind: "goal_off_track", ref: "g-leo",
    reason: "MTTR: off track 2 check-ins running (2026-12-05 and 2026-12-12)" },
  { user_id: "u-leo", name: "Leo Park", department: DEPTS.maintenance, kind: "kpi_worsening", ref: "mttr:line:line-a1",
    reason: "MTTR: worse 3 weeks running (40, 44, 48, 52)" },
  { user_id: "u-ana", name: "Ana Ruiz", department: DEPTS.maintenance, kind: "no_checkin", ref: "u-ana",
    reason: "No check-in in 3 weeks (last 2026-11-18)" },
];

function departmentRollup(key: string): DepartmentRollup {
  const members = PEOPLE.filter((p) => p.dept === key);
  const goals = members.reduce<[number, number, number]>((n, p) => [n[0] + p.goals[0], n[1] + p.goals[1], n[2] + p.goals[2]], [0, 0, 0]);
  return {
    id: `dept-${key}`, name: DEPTS[key], people: members.length, goals: counts(goals), slips: SLIPS.filter((s) => s.department === DEPTS[key]).length,
    kpis: members.flatMap((p) => (p.kpi ? [{ key: p.kpi[0], name: p.kpi[0], unit: p.kpi[2], owners: 1,
      worsening: p.kpi[0] === "MTTR" ? 1 : 0, no_data: p.kpi[1] == null ? 1 : 0 }] : [])),
  };
}

export const mockRollup = (): Rollup => ({ departments: Object.keys(DEPTS).map(departmentRollup), slips: SLIPS });

const project = (id: string, title: string, owner: string, line: [string, string], over: Partial<TeamProject>): TeamProject => ({
  id, title, line_id: line[0], line_name: line[1], owner_id: owner, owner_name: nameOf(owner),
  department: DEPTS[PEOPLE.find((p) => p.id === owner)?.dept ?? ""] ?? null, status: "in_progress", start_date: "2026-11-02",
  due_date: "2027-01-29", overdue: false, health: "on_track", risk_reason: null, goals: [], via: "subtree", ...over,
});
const FILLER: [string, string] = ["line-a1", "Filler line 1"];
const PACK: [string, string] = ["line-a2", "Packaging line 2"];
const PROJECTS: TeamProject[] = [
  project("proj-leo", "Capper jam fix", "u-leo", FILLER, { health: "off_track", risk_reason: "Owner posted off track on 2026-12-10: waiting for parts",
    goals: [{ id: "g-leo", title: "MTTR" }] }),
  project("proj-quinn", "Seal inspection rework", "u-quinn", PACK, { due_date: "2026-12-04", overdue: true, health: "at_risk",
    risk_reason: "Overdue since 2026-12-04", goals: [{ id: "g-quinn", title: "Scrap" }] }),
  project("proj-priya", "Changeover under 20 minutes", "u-priya", PACK, { goals: [{ id: "g-priya", title: "OEE" }] }),
  project("proj-ana", "Lubrication routes", "u-ana", FILLER, { health: null, status: "planned", start_date: null, due_date: null }),
  project("proj-wei", "Filler 1 PLC upgrade", "u-wei", FILLER, { via: "dotted" }),
];
export const mockProjects = (): TeamProject[] => PROJECTS;

export function mockPlant(plantId?: string): PlantView {
  if (plantId && plantId !== PLANT.id) throw new ApiError("FORBIDDEN", "This page is for the department's managers and plant leadership.", 403, null);
  return { plant_id: PLANT.id, plant_name: PLANT.name, plants: [PLANT], departments: mockRollup().departments };
}

export function mockDepartment(id: string): Department {
  const key = id.replace(/^dept-/, "");
  if (!DEPTS[key]) throw new ApiError("NOT_FOUND", "Department not found", 404, null);
  const roll = departmentRollup(key);
  const members = PEOPLE.filter((p) => p.dept === key);
  const ids = new Set(members.map((p) => p.id));
  const goal = key === "maintenance" ? "Cut MTTR to 40 minutes" : key === "quality" ? "Scrap under 1.5%" : "OEE to 75%";
  return {
    id, name: DEPTS[key], plant_id: PLANT.id, whole: true, goals: roll.goals, kpis: roll.kpis, people_count: members.length,
    department_goals: [{ id: `dg-${key}`, title: goal, status: key === "production" ? "on_track" : "at_risk", due: "2027-03-31" }],
    people: members.map(row).sort(byName), projects: PROJECTS.filter((p) => ids.has(p.owner_id)),
    open_work: { open: 7, overdue: members.reduce((n, p) => n + (p.overdue ?? 0), 0), waiting: key === "maintenance" ? 1 : 0 },
  };
}

const notes = new Map<string, Notes>();
const noteOf = (key: string): Notes => notes.get(key) ?? { notes: "", updated_at: null, last_met_at: null };
const put = (key: string, over: Partial<Notes>): Notes => {
  const n = { ...noteOf(key), ...over };
  notes.set(key, n);
  return n;
};

export function mockPrep(personId: string): Prep {
  const p = PEOPLE.find((x) => x.id === personId);
  if (!p) throw missing();
  const shared = noteOf(p.id);
  const off = p.goals[2] > 0;
  const title = p.kpi?.[0] ?? "Safety walks";
  return {
    user_id: p.id, name: p.name, title: p.title, level: p.level, department: DEPTS[p.dept], since: shared.last_met_at?.slice(0, 10) ?? "2026-11-15",
    goals: [{ id: `g-${p.id}`, title, status: off ? "off_track" : p.goals[1] ? "at_risk" : "on_track", due: "2027-03-31",
      checkins: p.checkin ? [{ on: p.checkin, status: off ? "off_track" : "on_track", note: off ? "Waiting for a capper spare" : "As planned" }] : [] }],
    wins: { minutes_per_day: 12, value_per_year: 9000, projects: [{ id: "proj-done", title: "Guard switch relocation" }],
      verified_tickets: [{ id: "T-1042", title: "Conveyor sensor false trips" }] },
    stuck: off ? [{ kind: "goal", reason: `Goal ${title} is off track`, href: "#goals" },
      { kind: "ticket", reason: "Ticket #1051 Capper jam: waiting for parts", href: "/tickets" }] : [],
    changes: [{ on: p.checkin ?? "2026-11-18", text: `Check-in on ${title}`, href: "#goals" }],
    shared,
  };
}
export const mockSaveNotes = (personId: string, text: string): Notes => put(personId, { notes: text, updated_at: new Date().toISOString() });
export const mockMet = (personId: string): Notes => put(personId, { last_met_at: new Date().toISOString() });
export const mockShared = (): SharedNote[] => [{ leader_id: "u-sam", leader_name: "Sam Ito", ...noteOf("leader:u-sam") }];
export const mockSaveShared = (leader: string, text: string): Notes => put(`leader:${leader}`, { notes: text, updated_at: new Date().toISOString() });
export const mockWeekly = (on: boolean): boolean => (weekly = on);
