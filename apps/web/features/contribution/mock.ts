/** Offline sample for the contribution pages (brief 229). Sample data; you are the plant director ("u-sam"). */
import type { AccessEntry, Contribution, Metric, Mode, Scope, Settings, Sort, Team } from "./types";

const FOOTER = "Facts from Racklore for discussion. Decisions about people are made by managers and HR, not by this software.";
const PEOPLE = [
  { id: "u-leo", name: "Leo Park", title: "Maintenance lead", department: "Maintenance and reliability", manager: "Maria Santos", direct: false },
  { id: "u-maria", name: "Maria Santos", title: "Maintenance manager", department: "Maintenance and reliability", manager: "Sam Reyes", direct: true },
  { id: "u-priya", name: "Priya Nair", title: "Production manager", department: "Production", manager: "Sam Reyes", direct: true },
  { id: "u-quinn", name: "Quinn Hale", title: "Quality manager", department: "Quality", manager: "Sam Reyes", direct: true },
];
const ME = { id: "u-sam", name: "Sam Reyes", title: "Plant manager", department: "Plant leadership", manager: null, direct: false };
const WINDOW = "the 90 days before this period";
let mode: Mode = "chain";
const notes: Record<string, Contribution["notes"]> = {};
const log: Record<string, AccessEntry[]> = {};

export const mockSettings = (): Settings => ({ mode, is_admin: true, me: ME.id });
export const mockSaveSettings = (next: Mode): Settings => { mode = next; return mockSettings(); };

const src = (label: string, href: string, detail = "", on: string | null = null) => ({ label, href, detail, on });
function metric(key: string, group: string, label: string, sources: Metric["sources"], display?: string, value?: number): Metric {
  const n = value ?? sources.length;
  return { key, group, label, value: n, display: display ?? String(n), sentence: `${label}: ${display ?? n}.`, context: "", sources };
}

export function mockRecord(id: string, period: string, view: "record" | "one_pager"): Contribution {
  const who = [...PEOPLE, ME].find((p) => p.id === id);
  if (!who) throw new Error("Person not found");
  (log[id] ??= []).unshift({ who: ME.name, action: view === "record" ? "viewed_record" : "viewed_one_pager", at: new Date().toISOString(), period });
  const project = src("Capper jam fix", "/projects/pr-capper", "120 min a month recovered, $300 a month saved", "2026-11-02");
  const goal = { id: "g1", title: "Cut MTTR to 40 minutes", state: "open", due: "2026-12-31", href: "/goals", checkins_kept: 8, checkins_due: 11 };
  return {
    person: { id: who.id, name: who.name, title: who.title, department: who.department, department_key: null, manager: who.manager },
    period: { key: period, label: period.includes("Q") ? `Q${period.slice(-1)} ${period.slice(0, 4)}` : period, start: "2026-10-01", end: "2026-12-31" },
    metrics: [
      metric("verified_minutes", "wins", "Verified minutes recovered", [project], "120", 120),
      metric("projects_led", "wins", "Projects finished as lead", [project]),
      metric("goals_open", "goals", "Goals open", [src(goal.title, "/goals", "open", goal.due)]),
      metric("checkins_kept", "goals", "Check-ins kept", [src(goal.title, "/goals", "8 of 11")], "8 of 11", 8),
      metric("tickets_work_order", "work", "Work orders closed", [src("#1042 Replace capper clutch", "/tickets/t-1", "closed", "2026-10-20")]),
      metric("only_cover", "skills", "Only cover", [src("Capper (Line A1)", "/lines/line-a1/skills", "only cover on the day shift")]),
    ],
    top_wins: [{ title: "Capper jam fix", href: "/projects/pr-capper", role: "led", on: "2026-11-02", minutes_per_month: 120, savings_per_month: 300 }],
    goals: [goal], open_goals: [goal],
    context: {
      workload: { open_items: 4, open_tickets: 3, open_projects: 0, open_goals: 1, lines_owned: 1, sentence: "Open now: 3 tickets, 0 projects, 1 goal. Lines owned: 1." },
      lines: [{ id: "line-a1", name: "Line A1", href: "/lines/line-a1", trust: "ok", baseline_oee: 0.52, plant_oee: 0.61, stop_rate: 3.1, plant_stop_rate: 2.0, window: WINDOW,
        sentence: `Line A1: OEE 52% (plant 61%) and 3.1 stops per 8 h (plant 2.0) over ${WINDOW}. Data trust: ok.` }],
    },
    charts: {
      wins_over_time: [{ label: "Oct", value: 0 }, { label: "Nov", value: 1 }, { label: "Dec", value: 0 }],
      goals_status: [{ label: "Met", value: 0 }, { label: "Missed", value: 0 }, { label: "Open", value: 1 }],
      work_by_kind: [{ label: "Work orders", value: 1 }],
      line_trend: [{ label: "Oct", lines: 0.53, plant: 0.6 }, { label: "Nov", lines: 0.58, plant: 0.62 }, { label: "Dec", lines: 0.6, plant: 0.62 }],
    },
    notes: notes[`${id}:${period}`] ?? {},
    footer: FOOTER,
    may: { write_person_note: id === ME.id, write_manager_note: id !== ME.id },
  };
}

export function mockSaveNote(id: string, period: string, text: string): void {
  const side = id === ME.id ? "person" : "manager";
  const key = `${id}:${period}`;
  notes[key] = { ...notes[key], [side]: text ? { text, author: ME.name, updated_at: new Date().toISOString() } : null };
}

export const mockAccess = (id: string): AccessEntry[] => log[id] ?? [];

export function mockTeam(period: string, scope: Scope, sort: Sort): Team {
  const people = PEOPLE.filter((p) => scope === "all" || p.direct)
    .sort((a, b) => (sort === "department" ? a.department.localeCompare(b.department) : 0) || a.name.localeCompare(b.name))
    .map(({ id, name, title, department }) => ({ id, name, title, department }));
  return { period: { key: period, label: period, start: "2026-10-01", end: "2026-12-31" }, scope, sort, total: people.length, people, next_cursor: null };
}
