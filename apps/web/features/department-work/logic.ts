/**
 * Department front doors (brief 227), pure rules: the kinds and their forms, SLA timers, escalation, approval of an
 * engineering change and cause minutes. The same rules as packages/store/src/store/department_work.py; both are
 * unit-tested. No React, no storage, no AI. The API's GET /department-work/kinds serves the server's copy.
 */
export const DEPARTMENTS = {
  plant_leadership: "Plant leadership", production: "Production", maintenance: "Maintenance and reliability", quality: "Quality",
  controls: "Controls and automation", process_engineering: "Process engineering", continuous_improvement: "Continuous improvement",
  npi: "NPI / launch",
} as const;
export type DepartmentKey = keyof typeof DEPARTMENTS;
export const isDepartment = (k: string): k is DepartmentKey => Object.prototype.hasOwnProperty.call(DEPARTMENTS, k);

export interface FieldDef { key: string; label: string; required: boolean; type: "text" | "date" | "choice"; choices: string[] }
export interface Kind { key: string; label: string; department: DepartmentKey; ticketKind: "follow_up" | "improvement"; team: string; slaHours: number; fields: FieldDef[] }

const text = (key: string, label: string, required = true): FieldDef => ({ key, label, required, type: "text", choices: [] });
export const PPAP_STATUSES = ["not_started", "in_progress", "submitted", "approved", "rejected"];
export const IDEA_CATEGORIES = ["safety", "quality", "speed", "waste", "other"];

const kind = (key: string, label: string, department: DepartmentKey, team: string, slaHours: number, fields: FieldDef[]): Kind =>
  ({ key, label, department, team, slaHours, fields, ticketKind: department === "continuous_improvement" ? "improvement" : "follow_up" });

export const KINDS: Kind[] = [
  kind("eng_change", "Engineering change request", "process_engineering", "Engineering", 120,
    [text("what", "What changes"), text("why", "Why"), text("affected", "Affected machines and SOPs")]),
  kind("standard_work", "Standard work update", "process_engineering", "Engineering", 240,
    [text("process", "Process or SOP"), text("change", "What to update")]),
  kind("cycle_time_study", "Cycle time study", "process_engineering", "Engineering", 336,
    [text("operation", "Operation"), text("why", "Why study it")]),
  kind("ci_idea", "Improvement idea", "continuous_improvement", "Continuous improvement", 168,
    [{ key: "category", label: "What it helps", required: true, type: "choice", choices: IDEA_CATEGORIES }, text("idea", "The idea", false)]),
  kind("kaizen", "Kaizen event", "continuous_improvement", "Continuous improvement", 336, [text("area", "Area"), text("goal", "Goal")]),
  kind("a3", "A3 problem solving", "continuous_improvement", "Continuous improvement", 336, [text("problem", "Problem"), text("project_id", "Project", false)]),
  kind("npi_issue", "Launch issue", "npi", "NPI", 48, [text("issue", "What is wrong"), text("product", "Product or launch")]),
  kind("ppap_item", "PPAP item", "npi", "NPI", 240,
    [text("element", "PPAP element"), { key: "due_on", label: "Due", required: true, type: "date", choices: [] },
      { key: "status", label: "Status", required: true, type: "choice", choices: PPAP_STATUSES }]),
  kind("gate_review", "Gate review", "npi", "NPI", 168, [text("launch", "Product or launch"), text("gate", "Gate")]),
  kind("escalation", "Escalation", "plant_leadership", "Plant leadership", 24, [text("reason", "Why it needs leadership")]),
];
export const kindOf = (key: string): Kind | undefined => KINDS.find((k) => k.key === key);
export const kindsFor = (d: DepartmentKey) => KINDS.filter((k) => k.department === d);

/** Ticket kinds from before brief 227, labelled with their department. None are added for them. */
export const EXISTING_KIND_DEPARTMENT: Record<string, DepartmentKey> = {
  work_order: "maintenance", quality_hold: "quality", rework: "quality", controls_check: "controls", follow_up: "production",
  improvement: "continuous_improvement",
};
export const EXISTING_KIND_SLA_HOURS: Record<string, number> = {
  work_order: 72, quality_hold: 24, rework: 72, controls_check: 72, follow_up: 168, improvement: 336,
};
export const APPROVER_TEAMS = ["Quality", "Production"];
export const CAUSE_DEPARTMENTS: DepartmentKey[] = ["quality", "controls", "process_engineering"];

export const words = (v: string) => v.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** The first problem with a form, or the trimmed form. */
export function cleanForm(kindKey: string, form: Record<string, string>): { ok: true; form: Record<string, string> } | { ok: false; message: string } {
  const k = kindOf(kindKey);
  if (!k) return { ok: false, message: "That kind of request does not exist." };
  const out: Record<string, string> = {};
  for (const f of k.fields) {
    const v = (form[f.key] ?? "").trim();
    if (!v) { if (f.required) return { ok: false, message: `Fill in: ${f.label}.` }; continue; }
    if (v.length > 1000) return { ok: false, message: `${f.label} can be up to 1000 characters.` };
    if (f.type === "choice" && !f.choices.includes(v)) return { ok: false, message: `${f.label} is one of: ${f.choices.join(", ")}.` };
    if (f.type === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(v)) return { ok: false, message: `${f.label} is a date like 2026-01-31.` };
    out[f.key] = v;
  }
  return { ok: true, form: out };
}

export function titleFor(kindKey: string, form: Record<string, string>): string {
  const k = kindOf(kindKey)!;
  const head = kindKey === "ci_idea" ? form.idea || `${words(form.category)} idea` : k.fields.map((f) => (f.type === "text" ? form[f.key] : "")).find(Boolean) ?? k.label;
  return `${k.label}: ${head.split("\n")[0]}`.slice(0, 200);
}

const HOUR = 3_600_000;
export const endOfDay = (day: string) => Date.parse(`${day}T23:59:59Z`);

export function slaDue(kindKey: string, createdAt: number, form: Record<string, string>): number {
  if (kindKey === "ppap_item" && form.due_on) return Math.max(endOfDay(form.due_on), createdAt + HOUR);
  return createdAt + (kindOf(kindKey)?.slaHours ?? 168) * HOUR;
}
export function existingDue(ticketKind: string, createdAt: number, dueOn: string | null): number {
  if (dueOn && endOfDay(dueOn) > createdAt) return endOfDay(dueOn);
  return createdAt + (EXISTING_KIND_SLA_HOURS[ticketKind] ?? 168) * HOUR;
}
/** How many SLA spans have run out. Exactly on time is not a breach. */
export function breachCount(createdAt: number, dueAt: number, end: number): number {
  const span = dueAt - createdAt;
  if (span <= 0 || end <= dueAt) return 0;
  return Math.ceil((end - createdAt) / span) - 1;
}
export const needsEscalation = (createdAt: number, dueAt: number, now: number) => breachCount(createdAt, dueAt, now) >= 2;

export type Decision = "approve" | "reject" | "changes";
export interface TeamState { team_id: string; name: string; state: "pending" | "approved" | "rejected" | "changes"; by_name: string | null; comment: string | null }
export interface Approval { state: "pending" | "approved" | "rejected" | "changes"; teams: TeamState[] }

/** The line book rules (brief 202): every team must approve, any can reject or ask for changes; the latest answer counts. */
export function approvalOf(decisions: { team: string; decision: Decision; by_name: string; comment: string }[]): Approval {
  const teams = APPROVER_TEAMS.map((name): TeamState => {
    const d = decisions.filter((x) => x.team === name).at(-1);
    return { team_id: name, name, state: !d ? "pending" : d.decision === "approve" ? "approved" : d.decision === "reject" ? "rejected" : "changes", by_name: d?.by_name ?? null, comment: d?.comment || null };
  });
  const has = (s: string) => teams.some((t) => t.state === s);
  return { teams, state: has("rejected") ? "rejected" : has("changes") ? "changes" : teams.every((t) => t.state === "approved") ? "approved" : "pending" };
}

export interface StopPart { stop_id: string; segment: number; started_at: string; line_name: string; machine_name: string | null; reason: string | null; minutes: number; department_key: string | null; line_id?: string | null; machine_id?: string | null }

/** Minutes per department: each tagged stop part's own minutes. */
export function causeTotals(parts: Pick<StopPart, "minutes" | "department_key">[]): Record<string, number> {
  const out: Record<string, number> = Object.fromEntries(CAUSE_DEPARTMENTS.map((d) => [d, 0]));
  for (const p of parts) if (p.department_key && p.department_key in out) out[p.department_key] += p.minutes;
  return out;
}
