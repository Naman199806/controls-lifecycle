/** Project templates (brief 201): statuses, fields and starter items for the kinds of work a plant plans. Everything a
 *  template makes is editable afterwards. Dates come from the project's start and due dates, never from a guess:
 *  an item's offset is days from the start, clamped to the due date. */
import { STEPS as LINE_SETUP_STEPS } from "../line-setup/logic";
import { addDays, diffDays } from "./board-logic";
import type { BoardConfig, FieldDef, Priority, StatusDef, Window } from "./board-types";
import type { Kind, Kpi } from "./types";

export const TEMPLATE_KEYS = ["shutdown", "changeover", "capa", "install", "kaizen", "blank",
  "a3", "kaizen_event", "apqp", "eng_change", "reliability", "plc_change", "changeover_reduction"] as const;
export type TemplateKey = (typeof TEMPLATE_KEYS)[number];

/** `phase` is the title of the milestone the item belongs to: a ticket that stalls there blocks that milestone. */
interface StarterItem { title: string; status: string; at: number; days: number; team?: string; kind?: string; priority?: Priority; phase?: string }
interface Template {
  key: TemplateKey; name: string; blurb: string; project_kind: Kind; scope: "line" | "plant";
  statuses: [string, string, boolean?][]; fields: FieldDef[]; items: StarterItem[]; milestones: { title: string; at: "start" | "end" | number }[];
  window: boolean;
  /** Department templates (docs/departments.md): whose way of working it is, the KPI it usually moves (224), and
   *  offsets that stretch to the project's own dates. */
  department?: string; default_kpi?: string; kpi?: Kpi; scale?: boolean;
}

const f = (id: string, name: string, type: FieldDef["type"], options: string[] = []): FieldDef => ({ id, name, type, options });

const PHASED_STATUSES: [string, string, boolean?][] = [["todo", "To do"], ["doing", "Doing"], ["blocked", "Blocked"], ["done", "Done", true]];

/** A department template: phases run one after another, each ends in a milestone and holds its checklist. */
function phased(o: {
  key: TemplateKey; name: string; department: string; blurb: string; project_kind: Kind; default_kpi: string; kpi: Kpi;
  phases: [string, number, string[]][];
}): Template {
  let from = 0;
  const items: StarterItem[] = [];
  for (const [phase, end, checklist] of o.phases) {
    for (const title of checklist) items.push({ title, status: "todo", at: from, days: Math.max(1, end - from), phase });
    from = end;
  }
  const { phases, ...rest } = o;
  return { ...rest, scope: "line", window: false, scale: true, statuses: PHASED_STATUSES, fields: [], items,
    milestones: phases.map(([title, end]) => ({ title, at: end })) };
}

const PPAP_ELEMENTS = [
  "Design records", "Authorized engineering change documents", "Customer engineering approval", "Design FMEA",
  "Process flow diagram", "Process FMEA", "Control plan", "Measurement system analysis", "Dimensional results",
  "Material and performance test results", "Initial process studies", "Qualified laboratory documentation",
  "Appearance approval report", "Sample production parts", "Master sample", "Checking aids",
  "Customer-specific requirements", "Part submission warrant",
];
const ppap = (from: number, to: number) => PPAP_ELEMENTS.slice(from - 1, to).map((t, i) => `PPAP ${from + i}: ${t}`);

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
    fields: [f("evidence", "Evidence", "text")], department: "Quality", default_kpi: "First pass yield", kpi: "quality",
    items: [
      { title: "D1 Form the team", status: "open", at: 0, days: 1, phase: "Containment in place" },
      { title: "D2 Describe the problem", status: "open", at: 0, days: 2, phase: "Containment in place" },
      { title: "D3 Contain it: protect the customer", status: "open", at: 0, days: 1, priority: "urgent", kind: "quality_hold", phase: "Containment in place" },
      { title: "D4 Find the root cause", status: "open", at: 2, days: 5, phase: "Root cause named" },
      { title: "D5 Choose the corrective action", status: "open", at: 7, days: 3, phase: "Closed" },
      { title: "D6 Put it in place and check it works", status: "open", at: 10, days: 7, phase: "Closed" },
      { title: "D7 Prevent it from coming back", status: "open", at: 17, days: 5, phase: "Closed" },
      { title: "D8 Close and thank the team", status: "open", at: 22, days: 1, kind: "follow_up", phase: "Closed" },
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
  a3: phased({
    key: "a3", name: "A3 problem solving", department: "Continuous improvement", project_kind: "improvement",
    default_kpi: "Verified minutes recovered", kpi: "oee", blurb: "One page from the problem to the follow-up.",
    phases: [
      ["Current condition agreed", 7, ["Background and why it matters", "Current condition, measured", "Target condition"]],
      ["Root cause agreed", 14, ["Root cause analysis (5 whys or fishbone)", "Check the cause at the machine"]],
      ["Countermeasures in place", 28, ["Choose countermeasures", "Implementation plan with owners", "Update the standard work"]],
      ["Results checked", 42, ["Measure before and after", "Follow-up and share what was learned"]],
    ],
  }),
  kaizen_event: phased({
    key: "kaizen_event", name: "Kaizen event", department: "Continuous improvement", project_kind: "improvement",
    default_kpi: "Verified minutes recovered", kpi: "oee", blurb: "Prepare, run a one-week event, sustain it for 30 days.",
    phases: [
      ["Event ready", 14, ["Charter and scope", "Pick the team and free their time", "Collect baseline data"]],
      ["Event week done", 19, ["Observe the process", "Try the changes on the line", "Write the new standard work", "Report out"]],
      ["30-day follow-up", 49, ["Close the newspaper actions", "Measure after 30 days"]],
    ],
  }),
  apqp: phased({
    key: "apqp", name: "APQP launch with PPAP", department: "NPI / launch", project_kind: "npi", default_kpi: "PPAP status",
    kpi: "quality", blurb: "The five APQP phases and the 18 PPAP elements (AIAG).",
    phases: [
      ["Plan and define", 14, ["Voice of the customer and program goals", "Preliminary parts list and process flow"]],
      ["Product design and development", 45, ["Design review and verification", ...ppap(1, 4)]],
      ["Process design and development", 75, ["Floor plan and packaging", ...ppap(5, 7)]],
      ["Product and process validation", 110, ["Production trial run", ...ppap(8, 18)]],
      ["Feedback and corrective action", 140, ["Reduce variation", "Capture lessons learned"]],
    ],
  }),
  eng_change: phased({
    key: "eng_change", name: "Engineering change", department: "Process engineering", project_kind: "improvement",
    default_kpi: "Cycle time against standard", kpi: "performance", blurb: "Request, assess, trial, release.",
    phases: [
      ["Change approved", 10, ["Describe the change and why", "Impact on quality, safety and cycle time", "Update the PFMEA", "Approvals"]],
      ["Trial passed", 24, ["Trial run", "Capability check (Cpk)"]],
      ["Released", 35, ["Update the SOPs and control plan", "Train every shift", "Confirm on the line after one week"]],
    ],
  }),
  reliability: phased({
    key: "reliability", name: "Reliability improvement", department: "Maintenance and reliability", project_kind: "improvement",
    default_kpi: "MTBF", kpi: "availability", blurb: "Find the bad actor, remove the failure, keep it out with the PM plan.",
    phases: [
      ["Failure mode confirmed", 14, ["Pull the failure history", "Pick the failure mode to remove", "Find the root cause"]],
      ["Fix installed", 35, ["Design the fix", "Order spares", "Install in a planned stop"]],
      ["PM plan updated", 63, ["Change the PM tasks and intervals", "Update the spares list", "Watch for repeat faults for 4 weeks"]],
    ],
  }),
  plc_change: phased({
    key: "plc_change", name: "PLC change and commissioning", department: "Controls and automation", project_kind: "retrofit",
    default_kpi: "PLC changes reviewed", kpi: "availability", blurb: "Back up, change, review, commission. Racklore never writes to the PLC.",
    phases: [
      ["Change reviewed", 7, ["Back up the running program", "Describe the change and the risk", "Review the program differences with a second person"]],
      ["Ready to commission", 14, ["Bench or simulation test", "Commissioning plan and rollback", "Agree the stop window"]],
      ["Commissioned", 18, ["I/O and safety checkout", "First-run watch", "Back up the new program", "Hand over to the shift"]],
    ],
  }),
  changeover_reduction: phased({
    key: "changeover_reduction", name: "Changeover reduction (SMED)", department: "Production", project_kind: "improvement",
    default_kpi: "Availability", kpi: "availability", blurb: "Film it, split internal from external, cut, standardise.",
    phases: [
      ["Baseline measured", 14, ["Time and film three changeovers", "List every step"]],
      ["New sequence tried", 35, ["Split internal and external steps", "Move steps outside the stop", "Cut and simplify the internal steps"]],
      ["New standard in use", 56, ["Write the standard changeover", "Train every shift", "Compare changeover times"]],
    ],
  }),
};

export interface TemplateStarter {
  config: Omit<BoardConfig, "line_ids">;
  items: { title: string; status: string; start_on: string | null; due_on: string | null; team: string; kind: string; priority: Priority; phase?: string }[];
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
  const last = Math.max(1, ...t.milestones.map((m) => (typeof m.at === "number" ? m.at : 0)));
  const stretch = (n: number) => (t.scale && span ? Math.round((n * span) / last) : n);
  const items = t.items.map((i) => {
    const s = start ? addDays(start, stretch(i.at)) : null;
    let e = s ? addDays(s, Math.max(0, stretch(i.at + i.days) - stretch(i.at) - 1)) : null;
    if (e && due && i.at >= 0 && e > due) e = due;
    return { title: i.title, status: i.status, start_on: s && e && s > e ? e : s, due_on: e, team: i.team ?? "", kind: i.kind ?? "task", priority: i.priority ?? "normal", phase: i.phase };
  });
  const milestones = !start ? [] : t.milestones.map((m) => {
    const d = m.at === "start" ? start : m.at === "end" ? (due ?? addDays(start, 30)) : addDays(start, Number.isInteger(m.at) ? stretch(m.at) : Math.round(m.at * (span || 30)));
    return { title: m.title, due_date: d };
  });
  return { config: { statuses, fields: t.fields.map((x) => ({ ...x, options: [...x.options] })), template: key, scope: t.scope, windows }, items, milestones, project_kind: t.project_kind };
}
