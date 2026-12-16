/** Offline sample for goals and the scorecard (no API configured). One plant, invented names and numbers. You are
 *  "Sam Reyes", the maintenance lead: you own the team goal, have one proposal to answer and two reports.
 *  Changes live only in this tab. Statuses are fixed in the sample; the real ones come from the API's rules. */
import { sampleCascade } from "./logic";
import type { CheckIn, Detail, Goal, GoalList, HistoryEvent, Meta, NewGoal, Period, Scorecard } from "./types";

const ME = "u-sam";
const period: Period = { id: "p-2027-q1", name: "2027-Q1", starts_on: "2027-01-01", ends_on: "2027-03-31", closed_at: null };

function goal(id: string, over: Partial<Goal>): Goal {
  return {
    id, title: "Recover downtime minutes", owner_kind: "person", owner_id: id, owner_name: "", person_id: ME,
    person_name: "Sam Reyes", kpi_key: "downtime_minutes", project_id: null, unit: "min", baseline: 100, target: 90,
    direction: "down", due: period.ends_on, parent_goal_id: null, period_id: period.id, status: "on_track",
    agreement: "accepted", awaiting_id: null, cadence: "weekly", projected: 90, has_data: true, closed: false,
    can_edit: false, is_mine: false, needs_my_answer: false, can_check_in: false, ...over,
  };
}

export function sampleGoals(): Goal[] {
  const dana = { person_id: "u-dana", person_name: "Dana Cole" };
  return [
    goal("g-company", { ...dana, owner_kind: "company", owner_name: "Company", baseline: 1000, target: 900, projected: 880 }),
    goal("g-plant", { ...dana, owner_kind: "plant", owner_name: "Lakeside plant", parent_goal_id: "g-company", baseline: 1000, target: 900, projected: 912, status: "at_risk" }),
    goal("g-maint", { owner_kind: "department", owner_name: "Maintenance", person_id: "u-mo", person_name: "Mo Haddad", parent_goal_id: "g-plant", baseline: 600, target: 520, projected: 540, status: "at_risk" }),
    goal("g-team", { owner_kind: "team", owner_name: "Packaging maintenance", parent_goal_id: "g-maint", baseline: 600, target: 520, projected: 515, can_edit: true, is_mine: true, can_check_in: true }),
    goal("g-ana", { owner_name: "Ana Ruiz", person_id: "u-ana", person_name: "Ana Ruiz", parent_goal_id: "g-team", title: "Cut infeed jam minutes", baseline: 300, target: 250, projected: 310, status: "off_track", can_edit: true }),
    goal("g-ben", { owner_name: "Ben Osei", person_id: "u-ben", person_name: "Ben Osei", parent_goal_id: "g-team", title: "Cut labeler stops", baseline: 300, target: 290, status: "proposed", agreement: "proposed", awaiting_id: ME, projected: null, has_data: false, can_edit: true, needs_my_answer: true }),
  ];
}

interface State { goals: Goal[]; checkins: Record<string, CheckIn[]>; history: Record<string, HistoryEvent[]>; settings: Meta["settings"]; n: number }
const fresh = (): State => ({
  goals: sampleGoals(),
  checkins: { "g-team": [{ id: "c-0", period_start: "2027-01-11", health: "at_risk", note: "Filler guide failed twice.", value: 570, author_name: "Sam Reyes" }] },
  history: {}, settings: { period_kind: "quarterly", peers_see_goals: false }, n: 0,
});
const state = fresh();

const find = (id: string) => {
  const g = state.goals.find((x) => x.id === id);
  if (!g) throw new Error("Goal not found");
  return g;
};
const change = (id: string, over: Partial<Goal>) => { state.goals = state.goals.map((g) => (g.id === id ? { ...g, ...over } : g)); return find(id); };
const log = (id: string, action: string, note = "") => {
  state.history[id] = [...(state.history[id] ?? []), { id: `e-${++state.n}`, action, actor_name: "Sam Reyes", note, at: "2027-01-19T09:00:00Z" }];
};

export const sample = {
  meta: (): Meta => ({
    me: ME, my_name: "Sam Reyes", tenant_id: "t-sample", is_admin: true, settings: state.settings, periods: [period],
    people: [{ user_id: "u-ana", name: "Ana Ruiz" }, { user_id: "u-ben", name: "Ben Osei" }],
    plants: [{ id: "pl-1", name: "Lakeside plant" }], departments: [{ id: "d-maint", name: "Maintenance" }],
  }),
  list: (): GoalList => ({ period, goals: state.goals }),
  detail: (id: string): Detail => {
    const g = find(id);
    const kids = state.goals.filter((x) => x.parent_goal_id === id);
    return {
      goal: g, history: state.history[id] ?? [], checkins: state.checkins[id] ?? [],
      prefill: g.has_data
        ? { value: 515, previous: 570, delta: -55, health: g.status === "proposed" ? "on_track" : g.status, text: "Went from 570 to 515 min (-55); target 520 min." }
        : { value: null, previous: null, delta: null, health: "at_risk", text: "No data yet for this measure." },
      cascade: kids.length && (g.can_edit || g.is_mine) ? sampleCascade(g, kids) : null,
    };
  },
  create: (body: NewGoal): Goal => {
    const id = `g-new-${++state.n}`;
    const mine = body.owner_id === ME;
    const person = body.owner_kind === "person" || body.owner_kind === "team" ? body.owner_id : ME;
    const g = goal(id, {
      ...body, due: body.due || period.ends_on, parent_goal_id: body.parent_goal_id ?? null,
      owner_name: body.owner_name ?? body.person_name ?? "", person_id: person, person_name: body.person_name ?? "Sam Reyes",
      direction: body.target < body.baseline ? "down" : "up", status: "proposed", agreement: "proposed",
      awaiting_id: mine ? "u-mo" : person, projected: null, has_data: false, can_edit: true, is_mine: mine,
    });
    state.goals = [...state.goals, g];
    log(id, mine ? "proposed" : "set");
    return g;
  },
  respond: (id: string, accept: boolean, note: string): Goal => {
    log(id, accept ? "accepted" : "sent_back", note);
    return change(id, { agreement: accept ? "accepted" : "sent_back", status: accept ? "on_track" : "proposed", needs_my_answer: false, awaiting_id: null });
  },
  edit: (id: string, over: { target?: number; note?: string }): Goal => {
    log(id, "changed", over.note);
    return change(id, { target: over.target ?? find(id).target, agreement: "proposed", status: "proposed", needs_my_answer: false, can_check_in: false });
  },
  checkIn: (id: string, health: CheckIn["health"], note: string): CheckIn => {
    const c: CheckIn = { id: `c-${++state.n}`, period_start: "2027-01-18", health, note, value: 515, author_name: "Sam Reyes" };
    state.checkins[id] = [c, ...(state.checkins[id] ?? []).filter((x) => x.period_start !== c.period_start)];
    return c;
  },
  settings: (s: Meta["settings"]) => { state.settings = s; },
  scorecard: (): Scorecard => ({
    goals: state.goals.filter((g) => g.is_mine), to_answer: state.goals.filter((g) => g.needs_my_answer),
    kpis: [{ kpi_key: "mttr", value: 42, status: "live" }, { kpi_key: "pm_compliance", value: null, status: "no_data", feed_hint: "Import PM work orders" }],
    projects: [{ id: "p-7", line_id: "l-1", title: "New infeed guard", status: "in_progress", due_date: "2027-02-15" }],
    overdue_tickets: [{ id: "t-1042", number: 1042, title: "Replace infeed jam sensor", due_on: "2027-01-15", priority: "high" }],
    changes: [{ on: "2027-01-18", goal_id: "g-team", text: "Recover downtime minutes: Went from 570 to 515 min (-55); target 520 min." },
      { on: "2027-01-15", goal_id: null, text: "Ticket #1042 became overdue: Replace infeed jam sensor" }],
  }),
};
