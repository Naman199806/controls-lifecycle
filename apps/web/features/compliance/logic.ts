/** Compliance pure helpers (brief 101): audit filters, labels, LOTO steps, evidence coverage. Unit-tested. */
import type {
  AuditEntry, AuditFilters, ClauseCoverage, EnergyKind, EvidenceItem, LineEvidence, LotoRecord, LotoStatus,
} from "./types";

export const ENERGY_KINDS: { value: EnergyKind; label: string }[] = [
  { value: "electrical", label: "Electrical" },
  { value: "pneumatic", label: "Pneumatic" },
  { value: "hydraulic", label: "Hydraulic" },
  { value: "mechanical", label: "Mechanical (motion, springs)" },
  { value: "gravity", label: "Gravity (raised parts)" },
  { value: "thermal", label: "Thermal" },
  { value: "chemical", label: "Chemical" },
  { value: "stored_electrical", label: "Stored electrical (capacitors, UPS)" },
  { value: "radiation", label: "Radiation (laser, X-ray)" },
  { value: "other", label: "Other" },
];

export function energyLabel(kind: string): string {
  return ENERGY_KINDS.find((k) => k.value === kind)?.label.replace(/ \(.*\)$/, "") ?? kind;
}

/** Status shown with text and a glyph (color is never the only signal). */
export const LOTO_STATUS: Record<LotoStatus, { label: string; glyph: string; tone: "danger" | "accent" | "success" }> = {
  locked: { label: "Locked out", glyph: "■", tone: "danger" },
  verified: { label: "Zero energy verified", glyph: "◆", tone: "accent" },
  released: { label: "Released", glyph: "○", tone: "success" },
};

export type LotoStep = "lock" | "verify" | "release";

/** The next thing a person does with this record, or null when it is closed. */
export function nextLotoStep(r: Pick<LotoRecord, "status">): LotoStep | null {
  if (r.status === "locked") return "verify";
  if (r.status === "verified") return "release";
  return null;
}

/** Releasing a record that was never verified (job cancelled) needs a note; the API enforces it too. */
export function releaseNeedsNote(r: Pick<LotoRecord, "status">): boolean {
  return r.status === "locked";
}

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** Query parameters for /audit from the page filters; drops empty values. Returns an error for bad ranges. */
export function auditQuery(f: AuditFilters): { query: Record<string, string>; error: string | null } {
  const query: Record<string, string> = {};
  for (const [k, v] of Object.entries(f)) {
    const t = typeof v === "string" ? v.trim() : v;
    if (t) query[k] = String(t);
  }
  for (const k of ["since", "until"] as const) {
    if (query[k] && !ISO_DAY.test(query[k])) return { query, error: "Dates must be YYYY-MM-DD." };
  }
  if (query.since && query.until && query.since > query.until) {
    return { query, error: "The start date is after the end date." };
  }
  if ((query.q ?? "").length > 200) return { query, error: "Search text is too long (200 characters max)." };
  return { query, error: null };
}

/** "Approved 8D report", "LOTO released", "POST /machines/{machine_id}/loto" -> a plain sentence. */
export function actionLabel(e: Pick<AuditEntry, "action" | "source" | "method" | "route">): string {
  if (e.source === "api") return `${e.method ?? ""} ${e.route ?? e.action}`.trim();
  const [table, verb] = e.action.split(".", 2);
  const what = TABLE_LABELS[table] ?? table.replace(/_/g, " ");
  return `${what} ${VERB_LABELS[verb] ?? verb?.replace(/_/g, " ") ?? ""}`.trim();
}

const TABLE_LABELS: Record<string, string> = {
  permissions: "Permissions", link: "Link", plant_security: "Session timeout",
  extraction: "AI proposal", improvement_proposal_status: "Improvement status", incident: "Incident",
  incident_event: "Incident event", incident_action: "Incident action", problem_report: "Problem report",
  api_key: "API key", hmi_view_token: "HMI view token", hmi_setting: "HMI setting", alarm_map: "Alarm map row",
  integration: "Integration", tenant_member: "Team member", tenant_invite: "Invite",
  compliance_setting: "Retention setting", loto_template: "LOTO template", loto_record: "LOTO record",
  sop: "SOP", sop_signoff: "SOP sign-off", pfmea_item: "PFMEA item", pm_task: "PM task",
};
const VERB_LABELS: Record<string, string> = {
  created: "created", updated: "updated", deleted: "deleted", revoked: "revoked", confirmed: "confirmed",
  rejected: "rejected", approved: "approved", in_review: "sent for review", draft: "back to draft",
  locked: "locked", verified: "verified", released: "released", resolved: "resolved", closed: "closed",
  accepted: "accepted", done: "done",
};

/** Short, stable person label from a user id when no name is known ("User 3f2a…"). */
export function personLabel(userId: string | null | undefined, names: Record<string, string> = {}): string {
  if (!userId) return "System";
  return names[userId] ?? `User ${userId.slice(0, 4)}…`;
}

export const SOURCE_LABEL: Record<AuditEntry["source"], string> = {
  api: "Request", db: "Data change", app: "App",
};

export const EVIDENCE_KIND: Record<EvidenceItem["kind"], string> = {
  problem_report: "8D / 3D report", sop: "SOP approval", pfmea: "PFMEA version", training: "Training sign-off",
};

/** Clauses with zero approved records first (the gaps an auditor will ask about), then by standard. */
export function coverageGaps(ev: Pick<LineEvidence, "coverage">): ClauseCoverage[] {
  return ev.coverage.filter((c) => c.records === 0);
}

export function evidenceCounts(ev: Pick<LineEvidence, "items">): { approved: number; pending: number } {
  let approved = 0, pending = 0;
  for (const i of ev.items) {
    if (i.approved) approved++;
    else pending++;
  }
  return { approved, pending };
}

export function sourceNote(state: string): string | null {
  if (state === "not_installed") return "Not installed yet";
  if (state === "unavailable") return "Could not be read";
  return null;
}

/** File name for a CSV export of the current filters. */
export function csvName(now = new Date()): string {
  return `audit-${now.toISOString().slice(0, 10)}.csv`;
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "–" : d.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

/** Validates the lockout form before it is sent: at least one lock with a person and a lock number. */
export function lockFormError(reason: string, locks: { person: string; lock_no: string }[]): string | null {
  if (!reason.trim()) return "Say why the machine is locked out.";
  const filled = locks.filter((l) => l.person.trim() || l.lock_no.trim());
  if (filled.length === 0) return "Add at least one padlock: who applied it and its number.";
  if (filled.some((l) => !l.person.trim() || !l.lock_no.trim())) return "Each padlock needs a person and a lock number.";
  return null;
}

export function templateError(sources: { label: string; isolation_point: string }[]): string | null {
  if (sources.length === 0) return "List at least one energy source.";
  if (sources.some((s) => !s.label.trim() || !s.isolation_point.trim())) {
    return "Each energy source needs a name and where it is isolated.";
  }
  return null;
}
