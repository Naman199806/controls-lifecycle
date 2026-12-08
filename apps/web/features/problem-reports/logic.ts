/** Pure helpers for the problem-solving report screens. No decisions live here: whether a report may go to review,
 *  what counts as evidence and what is a recurrence come from rules.problem_solving on the API (report.check,
 *  report.recurrence). These only label, group and copy data for editing. */
import type {
  Cause, Discipline, DisciplineSpec, DKey, Evidence, Issue, ProblemReport, Rca, ReportStatus, SixM, Suggestion,
} from "./types";

export const SIX_M: SixM[] = ["man", "machine", "method", "material", "measurement", "environment"];
export const SIX_M_LABEL: Record<SixM, string> = {
  man: "Man (people)", machine: "Machine", method: "Method", material: "Material", measurement: "Measurement",
  environment: "Environment",
};
export const STATUS_LABEL: Record<ReportStatus, string> = { draft: "Draft", in_review: "In review", approved: "Approved" };
export const KIND_LABEL = { "3d": "3D", "8d": "8D" } as const;
export const EVIDENCE_LABEL: Record<Evidence["kind"], string> = {
  incident: "Incident", event: "Log event", action: "Action item", part: "Part", downtime: "Downtime", kpi: "KPI",
  measurement: "Measurement", photo: "Photo", manual: "Manual", report: "Approved report", document: "Document",
  hypothesis: "Hypothesis",
};

export interface Content { title: string; disciplines: Record<string, Discipline>; rca: Rca }

export function contentOf(r: ProblemReport): Content {
  return structuredClone({ title: r.title, disciplines: r.disciplines, rca: r.rca });
}

export function sameContent(a: Content, b: Content): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Where a field's text came from: the AI draft or the incident record while unchanged, else the person. */
export function fieldOrigin(r: ProblemReport, d: DKey, field: string, text: string): "ai" | "record" | "person" | null {
  if (!text.trim()) return null;
  const m = r.draft.fields[`${d}.${field}`];
  return m && m.text === text ? m.origin : "person";
}

export function citesOf(r: ProblemReport, d: DKey, field: string): string[] {
  return r.draft.fields[`${d}.${field}`]?.cites ?? [];
}

export function issuesFor(issues: Issue[], d: DKey): Issue[] {
  return issues.filter((i) => i.discipline === d && !i.field?.startsWith("root_causes"));
}

const RCA_FIELDS = /^(problem|whys|effect|causes|is_is_not|root_causes)/;
export function rcaIssues(issues: Issue[]): Issue[] {
  return issues.filter((i) => (i.field && RCA_FIELDS.test(i.field)) || i.code === "no_root_cause");
}

export function actionIssues(issues: Issue[], actionId: string): Issue[] {
  return issues.filter((i) => i.field === `actions[${actionId}]`);
}

export function disciplineDone(spec: DisciplineSpec, issues: Issue[]): boolean {
  return !issues.some((i) => i.blocking && i.discipline === spec.key);
}

export function groupCauses(causes: Cause[]): Record<SixM, Cause[]> {
  const out = Object.fromEntries(SIX_M.map((m) => [m, [] as Cause[]])) as Record<SixM, Cause[]>;
  for (const c of causes) out[c.category]?.push(c);
  return out;
}

/** Adds an AI suggestion to the fishbone as "suggested" (a person accepts or rejects it next). */
export function addSuggestion(rca: Rca, s: Suggestion): Rca {
  if (rca.fishbone.causes.some((c) => c.id === s.id || c.text.toLowerCase() === s.text.toLowerCase())) return rca;
  const cause: Cause = { id: s.id, category: s.category, text: s.text, evidence: s.evidence, status: "suggested",
    origin: "ai", note: "" };
  return { ...rca, fishbone: { ...rca.fishbone, causes: [...rca.fishbone.causes, cause] } };
}

export function setCause(rca: Rca, id: string, patch: Partial<Cause>): Rca {
  return { ...rca, fishbone: { ...rca.fishbone, causes: rca.fishbone.causes.map((c) => (c.id === id ? { ...c, ...patch } : c)) } };
}

/** An accepted cause becomes a root cause statement with the same evidence (a person still edits it). */
export function promoteCause(rca: Rca, id: string): Rca {
  const c = rca.fishbone.causes.find((x) => x.id === id);
  if (!c || rca.root_causes.some((r) => r.statement === c.text)) return rca;
  return { ...rca, root_causes: [...rca.root_causes, { statement: c.text, category: c.category, kind: "occurrence", evidence: c.evidence }] };
}

export interface StatusAction { to: ReportStatus; label: string; needsReason: boolean; variant: "primary" | "secondary" | "danger" }

export function statusActions(r: ProblemReport): StatusAction[] {
  switch (r.status) {
    case "draft": return [{ to: "in_review", label: "Send to review", needsReason: false, variant: "primary" }];
    case "in_review": return [
      { to: "approved", label: "Approve", needsReason: false, variant: "primary" },
      { to: "draft", label: "Send back", needsReason: true, variant: "secondary" },
    ];
    case "approved": return [{ to: "draft", label: "Reopen as new version", needsReason: true, variant: "secondary" }];
  }
}

export function blockingCount(r: ProblemReport): number {
  return r.check.issues.filter((i) => i.blocking).length;
}

export function evidenceHref(e: Evidence, incidentId: string): string | null {
  if (e.kind === "event" && e.ref) return `/incidents/${encodeURIComponent(incidentId)}#ev-${encodeURIComponent(e.ref)}`;
  return null;
}

export function evidenceText(e: Evidence): string {
  return e.label || e.ref || EVIDENCE_LABEL[e.kind];
}

export function hasRealEvidence(ev: Evidence[]): boolean {
  return ev.some((e) => e.kind !== "hypothesis");
}

export function formatUtc(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC";
}

export function newId(prefix: string): string {
  return `${prefix}-${Math.random().toString(36).slice(2, 10)}`;
}

/** The recurrence banner text, or null when there is nothing to flag. */
export function recurrenceText(r: ProblemReport): string | null {
  const rec = r.recurrence;
  if (!rec?.recurring) return null;
  return rec.message;
}
