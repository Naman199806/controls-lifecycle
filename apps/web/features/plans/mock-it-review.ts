/** Offline IT review (brief 116): same shapes and rules as services/api/src/api/routes/it_review.py, synthetic data,
 *  kept in memory. The plant admin side works on the plans mock; the reviewer's public page uses a demo review. */
import { ApiError } from "../../lib/api/client";
import { pilotClock, pilotEnd, validateAsk, validateDecision, DOC_LINK } from "./logic";
import type { MockPlansDb } from "./mock-plans";
import type {
  ChecklistItem, ItAnswerIn, ItAskIn, ItDecisionIn, ItNotNeededIn, ItQuestionAdmin, ItReviewAdmin,
  ItReviewPublic, ItSendIn, PackSection, Permission, PilotClock, Plan,
} from "./types";

export const MOCK_LINK = "/it-review/it_review_sample";

const bad = (msg: string, status = 422, code = "REQUEST_INVALID") => new ApiError(code, msg, status, null);

export const PACK: PackSection[] = [
  { key: "data_flow", title: "Data flow", doc: "docs/security/data-flow.md", points: [
    "Browsers and the on-site collector talk HTTPS to the Racklore API; the collector connects out on 443 only and listens on no port.",
    "Files go to object storage by document id; parsed results go to one Postgres database in the region you choose.",
    "Nothing flows back to the plant floor: there is no path from Racklore to a controller."] },
  { key: "read_only", title: "Read-only proof", doc: "docs/security/read-only.md", points: [
    "No code in the product writes to a PLC, robot, HMI, MES or CMMS. Each connector is built so that it cannot, and a test fails if someone tries (see the permissions below).",
    "People write records about their own work (incidents, notes) to Racklore's database, never to equipment."] },
  { key: "storage", title: "What is stored where", doc: "docs/security/data-inventory.md", points: [
    "Company data: Postgres with row-level security per company; uploaded files: object storage, encrypted at rest.",
    "Logs carry request ids, never file contents, secrets or AI prompts.",
    "AI calls keep the model name, tokens and cost, never the prompt or the answer."] },
  { key: "deployment", title: "Air-gapped and on-site options", doc: "docs/security/README.md", points: [
    "Cloud: hosted, one region of your choice.",
    "On-site: the whole stack on one server in your plant (deploy/onprem). Nothing needs the internet; AI is off unless you turn it on. This is the air-gapped mode.",
    "Either way the collector runs on a Windows host you control and only reads."] },
  { key: "sub_processors", title: "Sub-processors", doc: "docs/security/sub-processors.md", points: [
    "On-site: none.",
    "Cloud: Supabase (database, sign-in, files), Fly.io (API and worker), Upstash (job queue, no file contents), Vercel or Netlify (web app), and, unless your company turns AI off, Anthropic or OpenAI for the text or photo of one request.",
    "Changes are announced before they take effect."] },
  { key: "export_deletion", title: "Export and deletion", doc: "docs/security/retention-and-deletion.md", points: [
    "Export everything at any time as CSV, JSON and PDF in documented formats.",
    "At the end of a pilot or contract: export, tenant and files deleted, keys revoked, confirmed in writing within 10 business days.",
    "A source-code escrow with a third-party agent can be part of your order."] },
];

export const PERMISSIONS: Permission[] = [
  { source: "File upload", we_ask_for: "Files a person chooses to upload, or a read-only share the collector watches (PLC projects, robot and HMI backups, manuals, CSV exports).",
    we_never: ["move, change or delete a file in your share", "connect to the device the file came from"],
    proof: "services/collector/src/collector/scanner.py; docs/collector.md" },
  { source: "OPC UA", we_ask_for: "A read-only OPC UA user: read, browse and subscribe on the nodes you map.",
    we_never: ["write a value", "call a method", "run with a user that could write (the collector checks every mapped node and refuses)"],
    proof: "services/collector/src/collector/opcua/readonly.py; services/collector/tests/opcua/test_opcua_readonly.py" },
  { source: "SQL database", we_ask_for: "A read-only login and an allow-list of SELECT statements by name.",
    we_never: ["run anything but an allow-listed SELECT", "commit a transaction (it is always rolled back)"],
    proof: "services/collector/src/collector/sql/guard.py; services/collector/tests/sql/test_sql_source.py" },
  { source: "Historian (PI Web API, Canary)", we_ask_for: "A read token or read-only identity for the points you choose: browse, read value, read recorded values.",
    we_never: ["write or annotate a value", "send anything but GET requests"],
    proof: "services/collector/src/collector/sources/historian.py; services/collector/src/collector/sources/http.py" },
];

export const CHECKLIST: ChecklistItem[] = [
  { key: "data_flow", label: "I read the data flow: outbound HTTPS 443 only, no inbound port" },
  { key: "read_only", label: "I checked the permissions: read-only for every source we connect" },
  { key: "storage", label: "I know what is stored where, and for how long" },
  { key: "deployment", label: "We chose cloud or on-site (air-gapped) hosting" },
  { key: "sub_processors", label: "The sub-processors are acceptable (or we run on-site)" },
  { key: "export_deletion", label: "We can export and delete our data" },
];

const stamp = (db: MockPlansDb, hh = "09:00") => `${db.today}T${hh}:00Z`;

function pilot(db: MockPlansDb, planId: string): Plan {
  const p = db.plans.find((x) => x.id === planId);
  if (!p) throw bad(`plan ${planId} not found`, 404, "STORE_NOT_FOUND");
  if (p.kind !== "pilot") throw bad("Only a pilot has an IT review and a pilot clock");
  return p;
}

export function mockClock(db: MockPlansDb, planId: string): PilotClock {
  const p = pilot(db, planId);
  const r = db.reviews[planId] ?? null;
  const start = r ? r.clock_start : p.status === "active" || p.status === "ended" ? p.start_date : null;
  return pilotClock({ planId, planStatus: p.status, review: r?.status ?? null, clockStart: start, today: db.today,
    fiscalMonth: p.fiscal_year_start_month });
}

function admin(db: MockPlansDb, planId: string): ItReviewAdmin {
  const r = db.reviews[planId] ?? null;
  const qs = r ? db.itQuestions[r.id] ?? [] : [];
  const live = r?.link_expires_at && r.link_expires_at > stamp(db) && r.status !== "approved";
  return { review: r ? structuredClone(r) : null, questions: structuredClone(qs),
    open_questions: qs.filter((q) => q.answer === null).length, link: live ? MOCK_LINK : null, clock: mockClock(db, planId) };
}

function hold(db: MockPlansDb, p: Plan) {
  if (p.status === "proposed") return;
  if (p.status !== "active") throw bad(`a ${p.status} pilot cannot wait for an IT review`, 409, "STORE_INVALID_TRANSITION");
  if ((db.criteria[p.id] ?? []).some((c) => c.confirmed_at)) throw bad("results are already confirmed on this pilot; its clock cannot be held", 409, "STORE_INVALID_TRANSITION");
  p.status = "proposed";
}

const plusDays = (iso: string, n: number) => { const d = new Date(`${iso}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };

export const mockItReview = {
  clock: mockClock,
  get: admin,
  send(db: MockPlansDb, planId: string, body: ItSendIn): ItReviewAdmin {
    const p = pilot(db, planId);
    const cur = db.reviews[planId];
    if (cur?.status === "approved") throw bad("IT already approved this pilot; its clock is running", 409, "STORE_INVALID_TRANSITION");
    hold(db, p);
    const exp = `${plusDays(db.today, body.expires_in_days ?? 14)}T09:00:00Z`;
    db.reviews[planId] = cur
      ? { ...cur, status: cur.status === "questions" ? "questions" : "pack_sent", link_expires_at: exp, pack_sent_at: stamp(db),
        reviewer_name: body.reviewer_name || cur.reviewer_name, reviewer_email: body.reviewer_email || cur.reviewer_email }
      : { id: `0194c300-0000-7000-8000-${String(db.seq++).padStart(12, "0")}`, plan_id: planId, status: "pack_sent",
        reviewer_name: body.reviewer_name || null, reviewer_email: body.reviewer_email || null, approved_on: null,
        clock_start: null, not_needed: false, notes: null, pack_sent_at: stamp(db), decided_at: null, link_expires_at: exp };
    return admin(db, planId);
  },
  notNeeded(db: MockPlansDb, planId: string, body: ItNotNeededIn): ItReviewAdmin {
    if (!body.by_name.trim()) throw bad("Enter your name.");
    const p = pilot(db, planId);
    const cur = db.reviews[planId];
    if (cur?.status === "approved") throw bad("this pilot's IT review is already approved", 409, "STORE_INVALID_TRANSITION");
    hold(db, p);
    Object.assign(p, { status: "active", start_date: db.today, end_date: pilotEnd(db.today) });
    db.reviews[planId] = { id: cur?.id ?? `0194c300-0000-7000-8000-${String(db.seq++).padStart(12, "0")}`, plan_id: planId,
      status: "approved", reviewer_name: body.by_name.trim(), reviewer_email: null, approved_on: db.today, clock_start: db.today,
      not_needed: true, notes: body.notes?.trim() || "No IT review needed (the plant said so).", pack_sent_at: cur?.pack_sent_at ?? null,
      decided_at: stamp(db), link_expires_at: null };
    return admin(db, planId);
  },
  stop(db: MockPlansDb, planId: string): ItReviewAdmin {
    const r = db.reviews[planId];
    if (!r) throw bad("no IT review for this plan", 404, "STORE_NOT_FOUND");
    r.link_expires_at = null;
    return admin(db, planId);
  },
  answer(db: MockPlansDb, planId: string, questionId: string, body: ItAnswerIn): ItQuestionAdmin {
    const r = db.reviews[planId];
    const q = r && (db.itQuestions[r.id] ?? []).find((x) => x.id === questionId);
    if (!q) throw bad("No such question on this pilot's IT review", 404, "STORE_NOT_FOUND");
    if (!body.answer.trim()) throw bad("Write the answer.");
    if ((body.doc_links ?? []).some((d) => !DOC_LINK.test(d))) throw bad("a document link is a docs/*.md path or a https://racklore.ai page");
    Object.assign(q, { answer: body.answer.trim(), answered_by: body.answered_by?.trim() || "Plant admin",
      answered_at: stamp(db, "10:00"), doc_links: body.doc_links ?? [] });
    return structuredClone(q);
  },
};

/* ---- the reviewer's public page, offline: a demo review on the sample plant ---- */

type Demo = { status: ItReviewPublic["status"]; reviewer_name: string | null; questions: ItReviewPublic["questions"] };
let demo: Demo | null = null;
const fresh = (): Demo => ({
  status: "questions", reviewer_name: "Ida Kowalski",
  questions: [
    { id: "q-1", question: "Does the collector need an inbound firewall rule into the OT network?", asked_by_name: "Ida Kowalski",
      asked_at: "2027-01-20T09:12:00Z", answer: "No. It connects out over HTTPS 443 to the API only and listens on no port.",
      answered_by: "Pat Moreno", answered_at: "2027-01-20T11:02:00Z", doc_links: ["docs/security/data-flow.md", "docs/security/read-only.md"] },
    { id: "q-2", question: "Can we run it on-site with no internet at all?", asked_by_name: "Ida Kowalski",
      asked_at: "2027-01-21T14:30:00Z", answer: null, answered_by: null, answered_at: null, doc_links: [] },
  ],
});

function view(d: Demo): ItReviewPublic {
  return { plant_name: "Akron Assembly", line_name: "Filler line 1", status: d.status, reviewer_name: d.reviewer_name,
    link_expires_at: "2027-02-03T09:00:00Z", pilot_days: 30,
    clock_message: "Approving starts the plant's free 30-day pilot today. Until you approve, the pilot's clock does not run.",
    pack: PACK, permissions: PERMISSIONS, checklist: CHECKLIST, questions: structuredClone(d.questions),
    security_page: "https://racklore.ai/security.html" };
}

export const mockPublicReview = {
  reset() { demo = null; },
  get(): ItReviewPublic { return view((demo ??= fresh())); },
  ask(body: ItAskIn): ItReviewPublic {
    const d = (demo ??= fresh());
    const err = validateAsk(body.question, body.name, body.email ?? "");
    if (err) throw bad(err);
    if (d.status !== "pack_sent" && d.status !== "questions") throw bad(`this review is ${d.status}`, 409, "STORE_INVALID_TRANSITION");
    d.questions.push({ id: `q-${d.questions.length + 1}`, question: body.question.trim(), asked_by_name: body.name.trim(),
      asked_at: "2027-01-22T09:00:00Z", answer: null, answered_by: null, answered_at: null, doc_links: [] });
    d.status = "questions";
    return view(d);
  },
  decide(body: ItDecisionIn): ItReviewPublic {
    const d = (demo ??= fresh());
    const err = validateDecision(body.decision, body.name, body.notes ?? "", body.checklist, CHECKLIST.map((c) => c.key));
    if (err) throw bad(err);
    if (d.status !== "pack_sent" && d.status !== "questions") throw bad(`this review is already ${d.status}`, 409, "STORE_INVALID_TRANSITION");
    Object.assign(d, { status: body.decision, reviewer_name: body.name.trim() });
    return view(d);
  },
};
