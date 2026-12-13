/** Offline stand-in for the management-of-change API (no API configured). It mirrors the server's routing
 *  (rules.moc_routing) only so the screens can be seen; on the real app the server decides who may approve. */
import { loadSession, saveSession } from "../../lib/session-state";
import { SLOT_LABEL, UNAPPROVED } from "./logic";
import type {
  Moc, MocApproval, MocDecision, MocFmeaOption, MocForm, MocKpiCheck, MocMachine, MocRouting, MocSlot, Person, SlotKey,
  Unapproved, UnapprovedList,
} from "./types";

export const PEOPLE: Person[] = [
  { user_id: "u-olga", name: "Olga Novak", role: "Line owner" },
  { user_id: "u-ben", name: "Ben Okafor", role: "Backup, safety reviewer" },
  { user_id: "u-erin", name: "Erin Walsh", role: "Requester" },
  { user_id: "u-carl", name: "Carl Mendes", role: "Controls engineer" },
];
const name = (id: string) => PEOPLE.find((p) => p.user_id === id)?.name ?? "Someone";
const SOURCE = "MOC routing moc-routing-1.0.0; ISO 9001:2015 8.5.6 (control of changes), IATF 16949:2016 8.5.6.1 (control of changes)";
const SAFETY_WORDS = /\b(loto|lock[\s-]?out|guard(?:s|ing)?|interlock(?:s)?|e[\s-]?stop|emergency[\s-]stop|light[\s-]curtain|safety[\s-](?:relay|plc|circuit))\b/i;

let viewer = "u-erin";
export const mockViewer = () => viewer;
export const setMockViewer = (id: string) => { viewer = id; };

const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString();
let seq = 0;
const nid = (p: string) => `${p}-${Date.now().toString(36)}-${(seq++).toString(36)}`;

export const MACHINES: MocMachine[] = [{ id: "m-capper", name: "Capper SC-400" }, { id: "m-filler", name: "Filler F-12" }];
export const FMEA_ROWS: MocFmeaOption[] = [
  { id: "fr-1", fmea_id: "fm-1", fmea_title: "Capper PFMEA", item: "Cap torque", failure_mode: "Cap under-torqued", severity: 8,
    occurrence: 5, detection: 4, rpn: 160, ap: "H", machine_id: "m-capper" },
  { id: "fr-2", fmea_id: "fm-1", fmea_title: "Capper PFMEA", item: "Starwheel", failure_mode: "Bottle jam at infeed", severity: 5,
    occurrence: 6, detection: 3, rpn: 90, ap: "M", machine_id: "m-capper" },
];

interface Db { mocs: Moc[]; changes: Unapproved[] }
let db: Db | null = null;

function seed(): Db {
  const base = (p: Partial<Moc> & Pick<Moc, "id" | "ref" | "title" | "kind" | "status">): Moc => ({
    line_id: "line-a1", reason: "New bottle format", machine_ids: ["m-capper"], machine_names: ["Capper SC-400"],
    risk_notes: null, fmea_rows: [], max_rpn: null, rollback_plan: "Restore the previous program from the baseline export",
    safety: false, safety_matched: [], requested_by: "u-erin", requester_name: "Erin Walsh", mine: false,
    submitted_at: day(-12), approved_at: day(-11), rejected_reason: null, implemented_at: day(-10), verified_at: day(-8),
    verify_note: "Three shifts, no jams", kpi_check: null, approvals: [], links: [], routing: null, next_step: "Verified and recorded.",
    created_at: day(-13), updated_at: day(-8), ...p,
  });
  const ap = (who: string, at: number): MocApproval => ({ id: nid("ap"), approver_id: who, approver_name: name(who),
    decision: "approve", comment: null, covering_for: null, created_at: day(at) });
  return {
    mocs: [base({ id: "moc-1", ref: "MOC-0001", title: "Starwheel pocket size for 1 l bottles", kind: "mechanical", status: "verified",
      approvals: [ap("u-olga", -11)], max_rpn: 90, fmea_rows: [FMEA_ROWS[1]] })],
    changes: [{ change_id: "chg-1", machine_id: "m-filler", machine_name: "Filler F-12", detected_at: day(-2), label: UNAPPROVED,
      summary: { rungs_changed: 2, tags_changed: 1 }, candidates: [], pending: [], href: "/machines/m-filler/changes?change=chg-1" }],
  };
}
const KEY = "racklore.mock.moc.v1";
const get = () => (db ??= loadSession<Db>(KEY) ?? seed());

function route(m: Moc): MocRouting {
  const words = SAFETY_WORDS.exec(`${m.title} ${m.reason} ${m.risk_notes ?? ""}`);
  const safety = m.safety || !!words;
  const slots: MocSlot[] = [];
  const slot = (key: SlotKey, rule: string, ids: string[]): void => {
    const satisfied = m.approvals.find((a) => a.decision === "approve" && ids.includes(a.approver_id ?? "") &&
      !slots.some((s) => s.satisfied_by === a.approver_id));
    slots.push({ key, label: SLOT_LABEL[key], rule, source: SOURCE, candidates: ids.filter((i) => i !== m.requested_by),
      candidate_names: ids.filter((i) => i !== m.requested_by).map(name), covering: null,
      satisfied_by: satisfied?.approver_id ?? null, satisfied_by_name: satisfied?.approver_name ?? null });
  };
  slot("line_owner", "MOC-ROUTE-1", ["u-olga"]);
  if (safety) slot("safety_reviewer", "MOC-SAFETY-1", ["u-ben"]);
  if (m.kind === "plc") slot("controls_engineer", "MOC-PLC-1", ["u-carl"]);
  const rejected = m.approvals.some((a) => a.decision === "reject");
  const pending = slots.filter((s) => !s.satisfied_by).map((s) => s.key);
  const approval = rejected ? "rejected" : pending.length === 0 ? "approved" : "pending";
  return { state: "routed", approval, safety, safety_matched: safety ? [...(m.safety ? ["flagged by requester"] : []), ...(words ? [words[0].toLowerCase()] : [])] : [],
    slots, pending, rules: ["MOC-ROUTE-1", ...(safety ? ["MOC-SAFETY-1"] : []), ...(m.kind === "plc" ? ["MOC-PLC-1"] : [])],
    reasons: safety ? ["Touches safety: needs the line owner and a safety reviewer."] : [], warnings: [],
    can_decide: m.status === "review" && slots.some((s) => s.candidates.includes(viewer)), source: SOURCE };
}

const NEXT: Record<Moc["status"], string> = {
  draft: "Submit it for approval.", review: "Waiting for the approvers below.",
  approved: "Make the change, then link the detected PLC change or mark it implemented.",
  rejected: "Rejected. Raise a new request if the change is still needed.", implemented: "The requester verifies the result.",
  verified: "Verified and recorded.",
};

function view(m: Moc): Moc {
  const routing = m.status === "draft" ? null : route(m);
  return { ...m, mine: m.requested_by === viewer, routing, next_step: NEXT[m.status] };
}

export const mockList = (status?: string): Moc[] =>
  get().mocs.filter((m) => !status || m.status === status).map(view);
export function mockGet(id: string): Moc {
  const m = get().mocs.find((x) => x.id === id);
  if (!m) throw new Error("Request not found");
  return view(m);
}

export function mockCreate(f: MocForm): Moc {
  const d = get();
  const rows = FMEA_ROWS.filter((r) => f.fmea_row_ids.includes(r.id));
  const m: Moc = {
    id: nid("moc"), line_id: "line-a1", ref: `MOC-${String(d.mocs.length + 1).padStart(4, "0")}`, kind: f.kind,
    title: f.title.trim(), reason: f.reason.trim(), machine_ids: f.machine_ids,
    machine_names: MACHINES.filter((x) => f.machine_ids.includes(x.id)).map((x) => x.name),
    risk_notes: f.risk_notes.trim() || null, fmea_rows: rows, max_rpn: rows.length ? Math.max(...rows.map((r) => r.rpn ?? 0)) : null,
    rollback_plan: f.rollback_plan.trim() || null, status: f.submit ? "review" : "draft", safety: f.safety, safety_matched: [],
    requested_by: viewer, requester_name: f.your_name.trim(), mine: true, submitted_at: f.submit ? day(0) : null,
    approved_at: null, rejected_reason: null, implemented_at: null, verified_at: null, verify_note: null, kpi_check: null,
    approvals: [], links: [], routing: null, next_step: "", created_at: day(0), updated_at: day(0),
  };
  d.mocs.unshift(m);
  saveSession(KEY, d);
  return view(m);
}

export function mockSubmit(id: string): Moc {
  const m = get().mocs.find((x) => x.id === id);
  if (!m) throw new Error("Request not found");
  if (!m.rollback_plan) throw new Error("A rollback plan is required before approval.");
  m.status = "review";
  m.submitted_at = day(0);
  return view(m);
}

export function mockDecide(id: string, decision: MocDecision, comment: string | null): Moc {
  const m = get().mocs.find((x) => x.id === id);
  if (!m) throw new Error("Request not found");
  const r = route(m);
  if (decision !== "comment" && !r.can_decide) throw new Error("You can't decide this change. Another approver is routed to it.");
  if (decision === "reject" && !comment) throw new Error("Say why you reject it.");
  m.approvals.push({ id: nid("ap"), approver_id: viewer, approver_name: name(viewer), decision, comment, covering_for: null, created_at: day(0) });
  if (decision === "reject") { m.status = "rejected"; m.rejected_reason = comment; }
  else if (decision === "approve" && route(m).approval === "approved") { m.status = "approved"; m.approved_at = day(0); }
  return view(m);
}

export function mockImplemented(id: string): Moc {
  const m = get().mocs.find((x) => x.id === id);
  if (!m || m.status !== "approved") throw new Error("Only an approved change is implemented");
  m.status = "implemented";
  m.implemented_at = day(0);
  return view(m);
}

export function mockLink(id: string, changeId: string): Moc {
  const d = get();
  const m = d.mocs.find((x) => x.id === id);
  const c = d.changes.find((x) => x.change_id === changeId);
  if (!m || !c) throw new Error("We could not find that. Refresh the page and try again.");
  if (!["approved", "implemented", "verified"].includes(m.status)) throw new Error("Link evidence to an approved change");
  m.links.push({ id: nid("lk"), plc_change_id: changeId, parameter_id: null, project_id: null, library_revision_id: null,
    retroactive: false, note: null, created_at: day(0), href: c.href });
  d.changes = d.changes.filter((x) => x.change_id !== changeId);
  if (m.status === "approved") { m.status = "implemented"; m.implemented_at = day(0); }
  return view(m);
}

export function mockKpi(): MocKpiCheck {
  return { label: "not_enough_data", oee_points: null, before_oee: null, after_oee: null,
    before_window: { start: day(-24), end: day(-10) }, after_window: { start: day(-10), end: day(0) }, source: "rules.kpi",
    note: "No production rows in the two windows (sample data). A comparison of two windows, not proof of cause." };
}

export function mockVerify(id: string, note: string, kpi: boolean): Moc {
  const m = get().mocs.find((x) => x.id === id);
  if (!m || m.status !== "implemented") throw new Error("Only an implemented change is verified");
  if (m.requested_by !== viewer) throw new Error("Only the requester verifies the result");
  m.status = "verified";
  m.verified_at = day(0);
  m.verify_note = note;
  m.kpi_check = kpi ? mockKpi() : null;
  return view(m);
}

export function mockUnapproved(): UnapprovedList {
  const d = get();
  const approved = d.mocs.filter((m) => m.kind === "plc" && m.status === "approved");
  const items = d.changes.map((c) => ({ ...c, candidates: approved.filter((m) => m.machine_ids.includes(c.machine_id))
    .map((m) => ({ id: m.id, ref: m.ref, title: m.title })) }));
  return { line_id: "line-a1", count: items.length, items,
    note: "Racklore only reads PLC exports. An unapproved change is flagged here; nothing blocks or changes the PLC." };
}

export function mockRegisterCsv(): string {
  const head = "Ref,Kind,Title,Status,Requested by,Approved by,Verified";
  return [head, ...get().mocs.map((m) => [m.ref, m.kind, JSON.stringify(m.title), m.status, m.requester_name,
    m.approvals.filter((a) => a.decision === "approve").map((a) => a.approver_name).join("; "), m.verified_at ?? ""].join(","))].join("\r\n");
}

export const mockMachines = (): MocMachine[] => MACHINES;
export const mockFmea = (machineIds: string[]): MocFmeaOption[] =>
  FMEA_ROWS.filter((r) => !r.machine_id || machineIds.includes(r.machine_id));
