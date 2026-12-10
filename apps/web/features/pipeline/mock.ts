/** Offline sample for the founder pipeline (brief 142): fictional organisations and people, dates relative to today.
 *  Used only when the app has no API configured. */
import { countsFrom } from "./logic";
import type { LinksIn, OutreachDraft, PipelineImport, PipelineOptions, PipelineSummary, Prospect, ProspectIn, ProspectLinks } from "./types";

const day = 86_400_000;
export const todayIso = () => new Date().toISOString().slice(0, 10);
const plus = (n: number) => new Date(Date.now() + n * day).toISOString().slice(0, 10);
const stamp = () => new Date().toISOString();

const NO_LINKS: ProspectLinks = {
  loi_id: null, loi_status: null, loi_label: null, loi_signed_on: null, plan_id: null, plan_status: null, plan_label: null,
  plan_start: null, plan_end: null, case_study_id: null, case_study_status: null, case_study_label: null, case_study_from_plan: false,
};

let seq = 0;
function p(over: Partial<Prospect>, links: Partial<ProspectLinks> = {}): Prospect {
  seq += 1;
  return {
    id: `00000000-0000-7000-8000-${String(seq).padStart(12, "0")}`, organisation: "", kind: "plant", person_name: null,
    person_role: null, city: null, state: null, source: null, notes: null, stage: "contacted", stage_from_record: false,
    hand_stage: "contacted", conversation_on: null, not_now_reason: null, not_now_on: null, next_action: null,
    next_action_on: null, overdue: false, links: { ...NO_LINKS, ...links }, created_at: stamp(), updated_at: stamp(), ...over,
  };
}

export const MOCK_PROSPECTS: Prospect[] = [
  p({ organisation: "Northfield Bottling (sample)", person_name: "Dana Ruiz", person_role: "Plant manager", city: "Akron", state: "OH",
      source: "Ohio MEP intro", notes: "Two filler lines; night-shift stops on line 3.", stage: "loi_signed", stage_from_record: true,
      hand_stage: "conversation_held", conversation_on: plus(-20), next_action: "Set up the pilot plan", next_action_on: plus(2) },
    { loi_id: "00000000-0000-7000-9000-000000000001", loi_status: "signed", loi_label: "Northfield Bottling · Dana Ruiz", loi_signed_on: plus(-3) }),
  p({ organisation: "Lakeside Snacks (sample)", person_name: "Chris Patel", person_role: "Maintenance lead", city: "Grand Rapids", state: "MI",
      source: "LinkedIn", stage: "loi_sent", stage_from_record: true, hand_stage: "conversation_held", conversation_on: plus(-12),
      next_action: "Follow up on the letter", next_action_on: plus(-1), overdue: true },
    { loi_id: "00000000-0000-7000-9000-000000000002", loi_status: "sent", loi_label: "Lakeside Snacks · Chris Patel" }),
  p({ organisation: "Great Lakes MEP Centre (sample)", kind: "manufacturing_group", person_name: "Morgan Lee", person_role: "Program director",
      city: "Columbus", state: "OH", source: "Conference", notes: "Offered intros to three member plants.", stage: "conversation_held",
      hand_stage: "conversation_held", conversation_on: plus(-6), next_action: "Send the one-pager for the member newsletter", next_action_on: plus(4) }),
  p({ organisation: "Riverbend Dairy (sample)", person_name: "Sam Okafor", person_role: "Reliability engineer", city: "Toledo", state: "OH",
      source: "Referral from Northfield", next_action: "Intro call", next_action_on: plus(1) }),
  p({ organisation: "Keystone Controls (sample)", kind: "integrator", person_name: "Jordan Kim", person_role: "Owner", city: "Pittsburgh", state: "PA",
      source: "ISA chapter meeting", stage: "contacted" }),
  p({ organisation: "Summit Packaging (sample)", person_name: "Alex Moreno", person_role: "Operations manager", city: "Erie", state: "PA",
      source: "Cold email", stage: "pilot_live", stage_from_record: true, hand_stage: "conversation_held", conversation_on: plus(-45) },
    { loi_id: "00000000-0000-7000-9000-000000000003", loi_status: "signed", loi_label: "Summit Packaging · Alex Moreno", loi_signed_on: plus(-30),
      plan_id: "00000000-0000-7000-9100-000000000001", plan_status: "active", plan_label: "Summit Packaging · pilot", plan_start: plus(-10), plan_end: plus(19) }),
  p({ organisation: "Harbor Beverage (sample)", person_name: "Riley Chen", person_role: "Plant engineer", city: "Buffalo", state: "NY",
      source: "Trade show", stage: "not_now", hand_stage: "conversation_held", conversation_on: plus(-25),
      not_now_reason: "Budget frozen until the next fiscal year", not_now_on: plus(-9) }),
];

let rows: Prospect[] = [...MOCK_PROSPECTS];

export const mockList = () => [...rows];

export function mockSummary(): PipelineSummary {
  const today = todayIso();
  const { counts, lines } = countsFrom(rows);
  const cut = plus(6);
  const due = rows.filter((x) => x.next_action_on && x.next_action_on <= cut && x.stage !== "not_now")
    .sort((a, b) => (a.next_action_on ?? "").localeCompare(b.next_action_on ?? ""));
  return { counts, deck_lines: lines, deck_text: lines.join("\n"), due, due_days: 7, today };
}

export const MOCK_OPTIONS: PipelineOptions = {
  kinds: [{ key: "plant", label: "Plant" }, { key: "manufacturing_group", label: "Manufacturing group" },
    { key: "integrator", label: "Integrator" }, { key: "investor_intro", label: "Investor intro" }],
  stages: [], hand_stages: ["contacted", "conversation_held"],
  lois: [
    { id: "00000000-0000-7000-9000-000000000001", label: "Northfield Bottling · Dana Ruiz", status: "signed", detail: "Filler line 3", linked_to: MOCK_PROSPECTS[0].id },
    { id: "00000000-0000-7000-9000-000000000002", label: "Lakeside Snacks · Chris Patel", status: "sent", detail: "Line 1", linked_to: MOCK_PROSPECTS[1].id },
    { id: "00000000-0000-7000-9000-000000000004", label: "Great Lakes member plant · Pat Doe", status: "draft", detail: "Line 2", linked_to: null },
  ],
  plans: [{ id: "00000000-0000-7000-9100-000000000001", label: "Summit Packaging (Summit)", status: "active", detail: null, linked_to: MOCK_PROSPECTS[5].id }],
  case_studies: [],
  csv_columns: ["organisation", "type", "person", "role", "city", "state", "source", "notes", "stage", "conversation_on", "not_now_reason", "next_action", "next_action_on"],
};

function put(x: Prospect): Prospect {
  const y = { ...x, updated_at: stamp() };
  rows = rows.some((r) => r.id === y.id) ? rows.map((r) => (r.id === y.id ? y : r)) : [...rows, y];
  return y;
}
const find = (id: string) => rows.find((r) => r.id === id)!;

export function mockCreate(b: ProspectIn): Prospect {
  return put(p({ ...b, person_name: b.person_name ?? null, person_role: b.person_role ?? null, city: b.city ?? null, state: b.state ?? null,
    source: b.source ?? null, notes: b.notes ?? null, next_action: b.next_action ?? null, next_action_on: b.next_action_on ?? null }));
}

export function mockUpdate(id: string, b: Partial<Prospect>): Prospect {
  return put({ ...find(id), ...b });
}

export function mockStage(id: string, stage: "contacted" | "conversation_held"): Prospect {
  const x = find(id);
  const conv = stage === "contacted" ? null : (x.conversation_on ?? todayIso());
  const shown = x.stage_from_record || x.stage === "not_now" ? x.stage : stage;
  return put({ ...x, hand_stage: stage, conversation_on: conv, stage: shown });
}

export function mockPark(id: string, reason: string | null): Prospect {
  const x = find(id);
  if (reason) return put({ ...x, not_now_reason: reason, not_now_on: todayIso(), stage: x.stage_from_record && x.links.loi_status === "signed" ? x.stage : "not_now" });
  return put({ ...x, not_now_reason: null, not_now_on: null, stage: x.stage === "not_now" ? x.hand_stage : x.stage });
}

export function mockLinks(id: string, b: LinksIn): Prospect {
  const x = find(id);
  const links = { ...x.links };
  if ("loi_id" in b) {
    const o = MOCK_OPTIONS.lois.find((l) => l.id === b.loi_id);
    Object.assign(links, { loi_id: b.loi_id ?? null, loi_status: o?.status ?? null, loi_label: o?.label ?? null });
  }
  if ("plan_id" in b) {
    const o = MOCK_OPTIONS.plans.find((l) => l.id === b.plan_id);
    Object.assign(links, { plan_id: b.plan_id ?? null, plan_status: o?.status ?? null, plan_label: o?.label ?? null });
  }
  return put({ ...x, links });
}

export function mockDelete(id: string): void {
  rows = rows.filter((r) => r.id !== id);
}

export function mockDraft(x: Prospect): OutreachDraft {
  return {
    status: "ok", subject: `${x.organisation.replace(" (sample)", "")}: stops on the line`,
    body: `Hi ${x.person_name?.split(" ")[0] ?? "there"},\n\n${x.source ? `${x.source} suggested I write. ` : ""}I am building Racklore, which puts what a technician needs at a line stop (manuals, PLC code, past work orders) in one place for one line. Would you have time for a short call?\n\nThanks`,
    message: null, label: "AI draft · needs review · uses only this record · Racklore never sends it (sample)", sent_by_racklore: false,
  };
}

export function mockImport(csv: string): PipelineImport {
  const lines = csv.split(/\r?\n/).filter((l) => l.trim());
  const created = lines.slice(1).map((l) => mockCreate({ organisation: l.split(",")[0] || "Unnamed (sample)", kind: "plant" }));
  return { created: created.length, items: created, skipped: [], notes: [] };
}

export function mockCsv(): string {
  return ["organisation,type,person,role,city,state", ...rows.map((r) => [r.organisation, r.kind, r.person_name ?? "", r.person_role ?? "", r.city ?? "", r.state ?? ""].join(","))].join("\n");
}
