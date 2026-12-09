/** Management of change (brief 125): labels, validation and small pure helpers. The server decides who may approve
 *  (rules.moc_routing); nothing here does. */
import type { Moc, MocForm, MocKind, MocRouting, MocStatus, SlotKey, UnapprovedList } from "./types";

export const KINDS: MocKind[] = ["plc", "parameter", "mechanical", "part_substitution", "procedure"];
export const KIND_LABEL: Record<MocKind, string> = {
  plc: "PLC change", parameter: "Parameter change", mechanical: "Mechanical / fixture", part_substitution: "Part substitution",
  procedure: "Procedure",
};
export const STATUSES: MocStatus[] = ["draft", "review", "approved", "rejected", "implemented", "verified"];
export const STATUS_LABEL: Record<MocStatus, string> = {
  draft: "Draft", review: "In review", approved: "Approved", rejected: "Rejected", implemented: "Implemented", verified: "Verified",
};
export const STATUS_TONE: Record<MocStatus, "neutral" | "info" | "success" | "danger" | "accent"> = {
  draft: "neutral", review: "info", approved: "accent", rejected: "danger", implemented: "accent", verified: "success",
};
export const SLOT_LABEL: Record<SlotKey, string> = {
  line_owner: "Line owner (or cover)", safety_reviewer: "Safety reviewer", controls_engineer: "Controls engineer",
};
export const UNAPPROVED = "Unapproved change";
export const READ_ONLY_NOTE = "Racklore only reads PLC exports. An unapproved change is flagged here; nothing blocks or changes the PLC.";

export const LIMITS = { title: 300, reason: 2000, notes: 4000, name: 120, machines: 50 } as const;

export function validateForm(f: MocForm): string[] {
  const out: string[] = [];
  if (!f.title.trim()) out.push("Give the change a title.");
  if (f.title.length > LIMITS.title) out.push(`The title is at most ${LIMITS.title} characters.`);
  if (!f.reason.trim()) out.push("Say why the change is needed.");
  if (f.reason.length > LIMITS.reason) out.push(`The reason is at most ${LIMITS.reason} characters.`);
  if (f.machine_ids.length === 0) out.push("Pick at least one affected machine.");
  if (f.machine_ids.length > LIMITS.machines) out.push(`Pick at most ${LIMITS.machines} machines.`);
  if (f.risk_notes.length > LIMITS.notes) out.push(`Risk notes are at most ${LIMITS.notes} characters.`);
  if (!f.your_name.trim()) out.push("Your name is required.");
  // The rollback plan is only required to send it for approval; a draft may leave it for later.
  if (f.submit && !f.rollback_plan.trim()) out.push("A rollback plan is required before approval.");
  if (f.rollback_plan.length > LIMITS.notes) out.push(`The rollback plan is at most ${LIMITS.notes} characters.`);
  return out;
}

export function emptyForm(name = ""): MocForm {
  return { kind: "plc", title: "", reason: "", machine_ids: [], risk_notes: "", fmea_row_ids: [], rollback_plan: "",
    safety: false, your_name: name, submit: false };
}

/** What the approvers still owe, in plain words. */
export function approvalLine(r: MocRouting | null): string {
  if (!r) return "";
  if (r.state === "unrouted") return "Waiting: nobody available can approve it yet.";
  if (r.approval === "approved") return "Every required approver has approved.";
  if (r.approval === "rejected") return "An approver rejected it.";
  const left = r.pending.map((k) => SLOT_LABEL[k]);
  return left.length ? `Still needs: ${left.join(", ")}.` : "";
}

export function slotWho(s: MocRouting["slots"][number]): string {
  if (s.satisfied_by_name) return `Approved by ${s.satisfied_by_name}`;
  if (s.candidate_names.length === 0) return "Nobody available";
  const who = s.candidate_names.join(" or ");
  return s.covering ? `${who} (covering)` : who;
}

export const isOpen = (m: Pick<Moc, "status">) => ["draft", "review", "approved", "implemented"].includes(m.status);
export const canVerify = (m: Pick<Moc, "status" | "mine">) => m.status === "implemented" && m.mine;
export const canMarkImplemented = (m: Pick<Moc, "status" | "mine">) => m.status === "approved" && m.mine;

export function unapprovedSummary(u: Pick<UnapprovedList, "count">): string {
  return u.count === 0 ? "Every detected PLC change has an approved request." :
    `${u.count} PLC change${u.count === 1 ? "" : "s"} without an approved request.`;
}

export function rpnLabel(rpn: number | null, ap: string | null): string {
  if (rpn == null) return ap ? `AP ${ap}` : "not scored";
  return ap ? `RPN ${rpn} · AP ${ap}` : `RPN ${rpn}`;
}

export function registerPath(lineId: string, format: "csv" | "pdf", status?: MocStatus): string {
  const q = new URLSearchParams({ format });
  if (status) q.set("status", status);
  return `/lines/${encodeURIComponent(lineId)}/moc/register?${q.toString()}`;
}

export function shortDate(iso: string | null): string {
  return iso ? iso.slice(0, 10) : "—";
}
