/** Project templates (brief 201): statuses, fields and starter items for the kinds of work a plant plans. Everything a
 *  template makes is editable afterwards. Dates come from the project's start and due dates, never from a guess:
 *  an item's offset is days from the start, clamped to the due date. */
import { STEPS as LINE_SETUP_STEPS } from "../line-setup/logic";
import { addDays, diffDays } from "./board-logic";
import type { BoardConfig, FieldDef, Priority, StatusDef, Window } from "./board-types";
import type { Kind } from "./types";

export const TEMPLATE_KEYS = ["shutdown", "changeover", "capa", "install", "kaizen", "blank"] as const;
export type TemplateKey = (typeof TEMPLATE_KEYS)[number];

interface StarterItem { title: string; status: string; at: number; days: number; team?: string; kind?: string; priority?: Priority }
interface Template {
  key: TemplateKey; name: string; blurb: string; project_kind: Kind; scope: "line" | "plant";
  statuses: [string, string, boolean?][]; fields: FieldDef[]; items: StarterItem[]; milestones: { title: string; at: "start" | "end" | number }[];
  window: boolean;
}

const f = (id: string, name: string, type: FieldDef["type"], options: string[] = []): FieldDef => ({ id, name, type, options });

export const TEMPLATES: Record<TemplateKey, Template> = {
  shutdown: {
    key: "shutdown", name: "Planned shutdown", project_kind: "retrofit", scope: "plant", window: true,
    blurb: "A stop window with lockout, parts, contractors, mechanical and controls work, restart. Shared across lines.",
    statuses: [["planned", "Planned"], ["ready", "Ready"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done", true]],
    fields: [f("contractor", "Contractor", "text"), f("permit", "Permit", "select", ["Not needed", "Open", "Approved"])],
    items: [
      { title: "Lockout/tagout plan and sign-off", status: "planned", at: -7, days: 3, kind: "controls_check", priority: "high" },
      { title: "Order long-lead parts", status: "planned", at: -21, days: 5 },
      { title: "Book contractors and crane", status: "planned", at: -14, days: 3 },
      { title: "Back up every PLC program before the stop", status: "planned", at: -1, days: 1, kind: "controls_check" },
      { title: "Mechanical work", status: "planned", at: 0, days: 3 },
      { title: "Controls checkout", status: "planned", at: 3, days: 1, kind: "controls_check" },
      { title: "Restart and first-hour watch", status: "planned", at: 4, days: 1 },
      { title: "Handover and lessons learned", status: "planned", at: 5, days: 2, kind: "follow_up" },
    ],
    milestones: [{ title: "Shutdown starts", at: "start" }, { title: "Restart", at: "end" }],
  },
  changeover: {
    key: "changeover", name: "Changeover / retrofit upgrade", project_kind: "retrofit", scope: "line", window: false,
    blurb: "Design, build, test and commission a change to a machine or a changeover.",
    statuses: [["backlog", "Backlog"], ["design", "Design"], ["build", "Build"], ["test", "Test"], ["done", "Done", true]],
    fields: [f("risk", "Risk", "select", ["Low", "Medium", "High"])],
    items: [
      { title: "Write the scope and success measure", status: "backlog", at: 0, days: 3 },
      { title: "Design review with maintenance and operators", status: "backlog", at: 3, days: 4 },
      { title: "Order parts", status: "backlog", at: 7, days: 3 },
      { title: "Build and bench test", status: "backlog", at: 10, days: 10 },
      { title: "Install in the stop window", status: "backlog", at: 20, days: 2 },
      { title: "Commission and train the shift", status: "backlog", at: 22, days: 3 },
    ],
    milestones: [{ title: "Design approved", at: 0.2 }, { title: "Go live", at: "end" }],
  },
  capa: {
    key: "capa", name: "Quality CAPA (8D)", project_kind: "quick_fix", scope: "line", window: false,
    blurb: "The eight disciplines as items, so each step has an owner and a date.",
    statuses: [["open", "Open"], ["in_progress", "In progress"], ["verified", "Verified", true]],
    fields: [f("evidence", "Evidence", "text")],
    items: [
      { title: "D1 Form the team", status: "open", at: 0, days: 1 },
      { title: "D2 Describe the problem", status: "open", at: 0, days: 2 },
      { title: "D3 Contain it: protect the customer", status: "open", at: 0, days: 1, priority: "urgent", kind: "quality_hold" },
      { title: "D4 Find the root cause", status: "open", at: 2, days: 5 },
      { title: "D5 Choose the corrective action", status: "open", at: 7, days: 3 },
      { title: "D6 Put it in place and check it works", status: "open", at: 10, days: 7 },
      { title: "D7 Prevent it from coming back", status: "open", at: 17, days: 5 },
      { title: "D8 Close and thank the team", status: "open", at: 22, days: 1, kind: "follow_up" },
    ],
    milestones: [{ title: "Containment in place", at: 1 }, { title: "Root cause named", at: 7 }, { title: "Closed", at: "end" }],
  },
  install: {
    key: "install", name: "New line install", project_kind: "capex", scope: "line", window: false,
    blurb: "Set up the new line in the app (the line setup steps), then install, commission and hand over.",
    statuses: [["planned", "Planned"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done", true]],
    fields: [f("vendor", "Vendor", "text")],
    items: [
      ...LINE_SETUP_STEPS.map((s, i): StarterItem => ({ title: `Line setup: ${s.label}`, status: "planned", at: i * 2, days: 2 })),
      { title: "Mechanical install", status: "planned", at: 10, days: 10 },
      { title: "Electrical and controls install", status: "planned", at: 14, days: 10 },
      { title: "Site acceptance test", status: "planned", at: 26, days: 3, kind: "controls_check" },
      { title: "Training and handover", status: "planned", at: 29, days: 3, kind: "follow_up" },
    ],
    milestones: [{ title: "Line set up in the app", at: 9 }, { title: "Site acceptance", at: 28 }, { title: "Handover", at: "end" }],
  },
  kaizen: {
    key: "kaizen", name: "Kaizen / improvement", project_kind: "improvement", scope: "line", window: false,
    blurb: "Try a small change, measure it, keep it or drop it.",
    statuses: [["idea", "Idea"], ["trying", "Trying"], ["measuring", "Measuring"], ["adopted", "Adopted", true]],
    fields: [f("saving", "Expected saving", "cost")],
    items: [
      { title: "Describe the problem and the change", status: "idea", at: 0, days: 2 },
      { title: "Try it on one shift", status: "idea", at: 2, days: 5 },
      { title: "Measure before and after", status: "idea", at: 7, days: 14 },
      { title: "Write the new standard work", status: "idea", at: 21, days: 3, kind: "follow_up" },
    ],
    milestones: [{ title: "Trial starts", at: 2 }, { title: "Decision: keep or drop", at: "end" }],
  },
  blank: {
    key: "blank", name: "Blank", project_kind: "improvement", scope: "line", window: false,
    blurb: "Three columns and nothing else. Add your own.", statuses: [["todo", "To do"], ["doing", "Doing"], ["done", "Done", true]],
    fields: [], items: [], milestones: [],
  },
};

export interface TemplateStarter {
  config: Omit<BoardConfig, "line_ids">;
  items: { title: string; status: string; start_on: string | null; due_on: string | null; team: string; kind: string; priority: Priority }[];
  milestones: { title: string; due_date: string }[];
  project_kind: Kind;
}

/** What a template creates for a project that runs from `start` to `due` (either may be empty: then items have no dates).
 *  Offsets are days from the start; negative offsets (prep before a stop) are kept; a bar never ends after the due date
 *  unless the offset itself says so. */
export function buildFromTemplate(key: TemplateKey, start: string | null, due: string | null): TemplateStarter {
  const t = TEMPLATES[key];
  const statuses: StatusDef[] = t.statuses.map(([k, label, done]) => ({ key: k, label, wip: null, done: !!done }));
  const windows: Window[] = t.window && start && due ? [{ start, end: due, label: "Shutdown window" }] : [];
  const span = start && due ? Math.max(1, diffDays(start, due)) : 0;
  const items = t.items.map((i) => {
    const s = start ? addDays(start, i.at) : null;
    let e = s ? addDays(s, Math.max(0, i.days - 1)) : null;
    if (e && due && i.at >= 0 && e > due) e = due;
    return { title: i.title, status: i.status, start_on: s && e && s > e ? e : s, due_on: e, team: i.team ?? "", kind: i.kind ?? "task", priority: i.priority ?? "normal" };
  });
  const milestones = !start ? [] : t.milestones.map((m) => {
    const d = m.at === "start" ? start : m.at === "end" ? (due ?? addDays(start, 30)) : addDays(start, Number.isInteger(m.at) ? m.at : Math.round(m.at * (span || 30)));
    return { title: m.title, due_date: d };
  });
  return { config: { statuses, fields: t.fields.map((x) => ({ ...x, options: [...x.options] })), template: key, scope: t.scope, windows }, items, milestones, project_kind: t.project_kind };
}
