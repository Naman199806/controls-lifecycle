/** Pure helpers for the PM audit table (brief 156): labels, tiles, evidence links. No decisions here. */
import type { PmAudit, PmAuditEvidence, PmAuditKind, PmAuditMachine } from "./types";

export const KIND_LABEL: Record<PmAuditKind, string> = {
  failure_despite_pm: "Failure despite PM",
  longer_than_oem: "Longer than the manual",
  low_completion: "Completion below 80%",
  never_finds: "Never finds anything",
};

export const KIND_TONE: Record<PmAuditKind, "danger" | "accent" | "info" | "neutral"> = {
  failure_despite_pm: "danger",
  longer_than_oem: "accent",
  low_completion: "accent",
  never_finds: "info",
};

export const EVIDENCE_LABEL: Record<PmAuditEvidence["kind"], string> = {
  pm_done: "PM work order", stop: "Stop", task: "PM task", manual_page: "Manual",
};

export function pct(x: number | null | undefined): string {
  return x == null ? "—" : `${Math.round(x * 100)}%`;
}

export function completionText(m: PmAuditMachine): string {
  if (m.completion_pct == null) return m.completion.length ? "No PM work orders" : "No PM due in 90 days";
  const due = m.completion.reduce((n, c) => n + c.due, 0);
  const done = m.completion.reduce((n, c) => n + Math.min(c.done, c.due), 0);
  return `${pct(m.completion_pct)} · ${done} of ${due}`;
}

/** Where a piece of evidence opens: incidents and manual pages have their own pages; work orders stay as text. */
export function evidenceHref(e: PmAuditEvidence, machineId: string): string | null {
  if (e.kind === "stop" && e.source === "incident") return `/incidents/${encodeURIComponent(e.ref)}`;
  if (e.kind === "manual_page" && e.document_id) {
    return `/machines/${encodeURIComponent(machineId)}/manuals`;
  }
  return null;
}

export function auditTiles(a: PmAudit): { label: string; value: string; hint?: string; tone?: "danger" | "accent" }[] {
  const c = a.audit.counts;
  const n = (k: string) => c[k] ?? 0;
  return [
    { label: "Machines flagged", value: `${n("machines_flagged")} of ${n("machines")}`, tone: n("machines_flagged") ? "accent" : undefined },
    { label: "Failures despite PM", value: String(n("failure_despite_pm")), hint: "Stop within 7 days of a PM", tone: n("failure_despite_pm") ? "danger" : undefined },
    { label: "PMs that find nothing", value: String(n("never_finds")), hint: "6 or more in a row" },
    { label: "OEM interval not found", value: String(n("oem_not_found")), hint: "Tasks no manual page states" },
  ];
}

/** Narrow the line's table to one machine (Machine › PM plan › Audit); flag ids stay as the line numbered them. */
export function forMachine(a: PmAudit, machineId?: string): PmAudit {
  if (!machineId) return a;
  return { ...a, audit: { ...a.audit, machines: a.audit.machines.filter((m) => m.machine_id === machineId) } };
}
