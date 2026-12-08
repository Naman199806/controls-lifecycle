/** Pure helpers for SOPs, one-point lessons and the skills matrix (brief 95). Unit-tested in logic.test.ts.
 *  The rule check itself runs on the API (rules.sop); nothing here decides whether an SOP may be approved. */
import type { Cell, Gap, Matrix, Person, Skill, Sop, SopDoc, SopStatus, Step, StepKind } from "./types";

const enc = encodeURIComponent;

export const KIND_LABEL = { sop: "SOP", opl: "One-point lesson" } as const;
export const STATUS_LABEL: Record<SopStatus, string> = { draft: "Draft", in_review: "In review", approved: "Approved" };
export const STEP_LABEL: Record<StepKind, string> = {
  prepare: "Prepare", isolate: "Isolate (LOTO)", hands_on: "Hands-on work", inspect: "Inspect", restore: "Restore",
  verify: "Verify",
};
export const STEP_KINDS: StepKind[] = ["prepare", "isolate", "hands_on", "inspect", "restore", "verify"];
export const LEVEL_SHORT = ["0", "1", "2", "3", "4"] as const;

export const sopsHref = (lineId: string) => `/lines/${enc(lineId)}/sops`;
export const skillsHref = (lineId: string) => `/lines/${enc(lineId)}/skills`;
export const sopHref = (lineId: string, id: string) => `/lines/${enc(lineId)}/sops/${enc(id)}`;
export const photoHref = (incidentId: string, eventId: string) => `/incidents/${enc(incidentId)}#event-${enc(eventId)}`;

export function formatUtc(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** Where a drafted item came from, while it is unchanged: the AI (cited), the record, or a person. */
export function itemOrigin(sop: Sop, path: string, now: unknown, then: unknown): "ai" | "record" | "person" | null {
  const meta = sop.draft.items[path];
  if (!meta) return null;
  return JSON.stringify(now) === JSON.stringify(then) ? meta.origin : "person";
}

export function blockingCount(sop: Pick<Sop, "check">): number {
  return sop.check.issues.filter((i) => i.blocking).length;
}

/** Issues pinned to one step ("steps[2]" or "steps[2].caution"). */
export function stepIssues(sop: Pick<Sop, "check">, index: number) {
  return sop.check.issues.filter((i) => i.field === `steps[${index}]` || i.field?.startsWith(`steps[${index}].`));
}

let seq = 0;
export function newStepId(doc: SopDoc): string {
  const taken = new Set(doc.steps.map((s) => s.id));
  for (let n = doc.steps.length + 1; ; n++) {
    const id = `s${n}`;
    if (!taken.has(id)) return id;
    if (n > 10_000) return `s${Date.now()}-${seq++}`;
  }
}

export function addStep(doc: SopDoc, kind: StepKind, at = doc.steps.length): SopDoc {
  const step: Step = { id: newStepId(doc), kind, text: "", caution: "", photo: null, cites: [] };
  const steps = [...doc.steps];
  steps.splice(Math.max(0, Math.min(at, steps.length)), 0, step);
  return { ...doc, steps };
}

/** Put a lock-out / tag-out step before the first hands-on step (the most common fix the rules ask for). */
export function insertLotoBeforeWork(doc: SopDoc): SopDoc {
  const first = doc.steps.findIndex((s) => s.kind === "hands_on");
  const at = first < 0 ? doc.steps.length : first;
  const next = addStep(doc, "isolate", at);
  next.steps[at] = { ...next.steps[at], text: "Lock out and tag out every energy source; try-start to verify zero energy" };
  return next;
}

export function moveStep(doc: SopDoc, index: number, by: -1 | 1): SopDoc {
  const to = index + by;
  if (to < 0 || to >= doc.steps.length) return doc;
  const steps = [...doc.steps];
  [steps[index], steps[to]] = [steps[to], steps[index]];
  return { ...doc, steps };
}

export function removeStep(doc: SopDoc, index: number): SopDoc {
  return { ...doc, steps: doc.steps.filter((_, i) => i !== index) };
}

export function updateStep(doc: SopDoc, index: number, patch: Partial<Step>): SopDoc {
  return { ...doc, steps: doc.steps.map((s, i) => (i === index ? { ...s, ...patch } : s)) };
}

/** Lines of a text area into a clean list (PPE, tools, cautions). */
export function linesOf(v: string): string[] {
  return v.split("\n").map((x) => x.trim()).filter(Boolean);
}

export function sameDoc(a: SopDoc, b: SopDoc): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export type StatusAction = { to: SopStatus; label: string; needsReason: boolean; variant: "primary" | "secondary" };

export function statusActions(sop: Pick<Sop, "status" | "check">): StatusAction[] {
  if (sop.status === "draft") return [{ to: "in_review", label: "Send for review", needsReason: false, variant: "primary" }];
  if (sop.status === "in_review") {
    return [
      { to: "approved", label: "Approve", needsReason: false, variant: "primary" },
      { to: "draft", label: "Send back", needsReason: true, variant: "secondary" },
    ];
  }
  return [{ to: "draft", label: "Reopen as new version", needsReason: true, variant: "secondary" }];
}

// ---- list ---------------------------------------------------------------------------------------

export interface SopFilter { kind: "all" | "sop" | "opl"; status: "all" | SopStatus; q: string }

export function filterSops(items: Sop[], f: SopFilter): Sop[] {
  const q = f.q.trim().toLowerCase();
  return items.filter((x) => (f.kind === "all" || x.kind === f.kind) && (f.status === "all" || x.status === f.status)
    && (!q || [x.title, x.machine_name ?? "", x.fault_code ?? ""].some((v) => v.toLowerCase().includes(q))));
}

export function countByStatus(items: Sop[]): Record<SopStatus, number> {
  const out: Record<SopStatus, number> = { draft: 0, in_review: 0, approved: 0 };
  for (const x of items) out[x.status] += 1;
  return out;
}

// ---- skills matrix ------------------------------------------------------------------------------

export function cellOf(m: Matrix, personId: string, skillKey: string): Cell | undefined {
  return m.cells.find((c) => c.person_id === personId && c.skill_key === skillKey);
}

/** People grouped by shift in the matrix's shift order; people without a shift last. */
export function peopleByShift(m: Matrix): { shift: string; people: Person[] }[] {
  const order = [...m.shifts, ""];
  return order.map((shift) => ({ shift, people: m.people.filter((p) => (p.shift || "") === shift) }))
    .filter((g) => g.people.length > 0);
}

export function gapFor(m: Matrix, skillKey: string, shift: string): Gap | undefined {
  return m.gaps.find((g) => g.skill_key === skillKey && g.shift === shift);
}

/** Skills grouped by machine (the machine skill first, then its fault codes), in the matrix order. */
export function skillGroups(m: Matrix): { machineId: string | null; title: string; skills: Skill[] }[] {
  const out: { machineId: string | null; title: string; skills: Skill[] }[] = [];
  for (const s of m.skills) {
    const g = out.find((x) => x.machineId === s.machine_id);
    const title = s.name.split(" · ")[0];
    if (g) g.skills.push(s);
    else out.push({ machineId: s.machine_id, title, skills: [s] });
  }
  return out;
}

export function shortSkillName(s: Skill): string {
  const parts = s.name.split(" · ");
  return parts.length > 1 ? parts.slice(1).join(" · ") : s.name;
}

export function proposalCount(m: Matrix): number {
  return m.cells.filter((c) => c.proposed_level != null).length;
}

export function shiftLabel(shift: string): string {
  return shift ? shift.charAt(0).toUpperCase() + shift.slice(1) : "No shift";
}
