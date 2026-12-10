/** Offline case studies: same shapes and rules as the API (mirrored in ./logic), synthetic data, kept in memory for the
 *  session. The seed is one ended SAMPLE pilot with measured results and NO study: nothing is pre-approved, no customer,
 *  quote or logo is invented, and because it is demo data nothing built from it can be published. */
import { ApiError } from "../../lib/api/client";
import { canMove, DEFAULT_LABEL, sendChecks, validateApproval } from "./logic";
import type {
  CaseStudies, CaseStudy, CaseStudyAnswer, CaseStudyApprovalView, CaseStudyApprove, CaseStudyCreate, CaseStudyExcluded,
  CaseStudyMetric, CaseStudyPatch, CaseStudyPilot, CaseStudyPreview, CaseStudySent, CaseStudyStatus,
} from "./types";

export const MOCK_SOURCE = "Racklore case study rule case-study-1: a case study shows only measured results, each with its data window and its source record. Estimates are never shown.";
const NOTICE = "Only measured results with their data window and source are shown; never an estimate. Anonymized unless the plant approves its name. Nothing is published until the plant approves it.";

export interface MockCaseStudiesDb {
  pilots: (CaseStudyPilot & { shown: CaseStudyMetric[]; excluded: CaseStudyExcluded[] })[];
  studies: CaseStudy[];
  tokens: Record<string, string>;
  seq: number;
}

const now = () => new Date().toISOString();
const bad = (msg: string, status = 422) =>
  new ApiError(status === 409 ? "STORE_INVALID_TRANSITION" : status === 404 ? "STORE_NOT_FOUND" : "STORE_INVALID_INPUT", msg, status, null);

export function seedCaseStudies(): MockCaseStudiesDb {
  const pilot = { start: "2027-01-04", end: "2027-02-02" };
  const impactBefore = { start: "2026-12-05", end: "2027-01-03" };
  const shown: CaseStudyMetric[] = [
    { key: "faults_solved", label: "Faults solved", value: 6, unit: "faults", window: pilot, source: "work_orders:plan:sample-pilot",
      evidence: [], note: "Corrective work orders closed during the pilot, from the plant's CMMS." },
    // rules.impact (brief 140): the 30 days before the pilot against its first 30 days, at least 10 stops each side
    { key: "mttr", label: "MTTR (mean minutes to running again)", value: -21.5, unit: "minutes", before: 64.2, after: 42.7,
      window: pilot, before_window: impactBefore, source: "work_orders:plan:sample-pilot", evidence: [],
      note: "From the plant's CMMS work orders: 770.4 stop minutes / 12 stops = 64.2 min (2026-12-05 to 2027-01-03); 469.7 stop minutes / 11 stops = 42.7 min (2027-01-04 to 2027-02-02)." },
    { key: "downtime_recovered", label: "Downtime minutes recovered per month", value: 300.7, unit: "minutes/month",
      window: pilot, before_window: impactBefore, source: "work_orders:plan:sample-pilot", evidence: [],
      note: "770.4 min / 30 days x 30 = 770.4 min/month before; 469.7 min / 30 days x 30 = 469.7 min/month during; 770.4 - 469.7 = 300.7 min/month" },
    { key: "discontinued_parts", label: "Discontinued parts found", value: 3, unit: "parts", window: pilot,
      source: "pilot_result:sample-r1", evidence: ["sample:line-health-report"], note: "Found 3 discontinued parts with no spare" },
  ];
  const excluded: CaseStudyExcluded[] = [
    { key: "result_stop_avoided", label: "Avoided a stop", reason: "an estimate, not a measurement; case studies show measured results only" },
    { key: "oee_change", label: "OEE change", reason: "not enough data (fewer than 10 production days on a side)" },
  ];
  return {
    pilots: [{ plan_id: "sample-pilot", plant_id: "sample-plant", start_date: pilot.start, end_date: pilot.end, studies: 0, shown, excluded }],
    studies: [], tokens: {}, seq: 0,
  };
}

function find(db: MockCaseStudiesDb, id: string): CaseStudy {
  const s = db.studies.find((x) => x.id === id);
  if (!s) throw bad(`case study ${id} not found`, 404);
  return s;
}

function save(db: MockCaseStudiesDb, next: CaseStudy): CaseStudy {
  const who = next.anonymized ? next.anonymized_label : next.plant_display_name || next.anonymized_label;
  const s = { ...next, who, public: next.status === "published", updated_at: now() };
  db.studies = db.studies.map((x) => (x.id === s.id ? s : x));
  return s;
}

function move(db: MockCaseStudiesDb, cur: CaseStudy, to: CaseStudyStatus, extra: Partial<CaseStudy> = {}): CaseStudy {
  if (!canMove(cur.status, to)) throw bad(`a ${cur.status.replace(/_/g, " ")} study cannot become ${to.replace(/_/g, " ")}`, 409);
  return save(db, { ...cur, ...extra, status: to });
}

function byToken(db: MockCaseStudiesDb, token: string): CaseStudy {
  const id = db.tokens[token];
  const s = id ? db.studies.find((x) => x.id === id) : undefined;
  if (!s || s.status !== "sent_for_approval") throw bad("this approval link is used, expired or withdrawn", 404);
  return s;
}

export const mockCaseStudies = {
  page(db: MockCaseStudiesDb): CaseStudies {
    return {
      studies: [...db.studies].reverse(), demo_data: true, source: MOCK_SOURCE,
      ended_pilots: db.pilots.map((p) => ({ plan_id: p.plan_id, plant_id: p.plant_id, start_date: p.start_date, end_date: p.end_date,
        studies: db.studies.filter((s) => s.plan_id === p.plan_id).length })),
    };
  },

  preview(db: MockCaseStudiesDb, planId: string): CaseStudyPreview {
    const p = db.pilots.find((x) => x.plan_id === planId);
    if (!p) throw bad(`plan ${planId} not found`, 404);
    return { plan_id: planId, shown: p.shown, excluded: p.excluded, rule_version: "case-study-1", source: MOCK_SOURCE };
  },

  create(db: MockCaseStudiesDb, planId: string, body: CaseStudyCreate): CaseStudy {
    const p = db.pilots.find((x) => x.plan_id === planId);
    if (!p) throw bad(`plan ${planId} not found`, 404);
    if (!body.title.trim()) throw bad("title is required");
    const t = now();
    const s: CaseStudy = {
      id: `study-${++db.seq}`, plan_id: planId, status: "draft", title: body.title.trim(), summary: body.summary.trim(),
      anonymized: true, anonymized_label: body.anonymized_label?.trim() || DEFAULT_LABEL, plant_display_name: null,
      who: body.anonymized_label?.trim() || DEFAULT_LABEL, metrics: p.shown, excluded: p.excluded, rule_version: "case-study-1",
      quote_text: null, quote_by: null, quote_approved_at: null, contact_name: null, contact_email: null, sent_at: null,
      link_expires_at: null, change_request: null, approval: null, approved_at: null, published_at: null, withdrawn_at: null,
      demo_data: true, public: false, created_at: t, updated_at: t, notice: NOTICE,
    };
    db.studies.push(s);
    return s;
  },

  patch(db: MockCaseStudiesDb, id: string, body: CaseStudyPatch): CaseStudy {
    const cur = find(db, id);
    if (cur.status !== "draft") throw bad(`a ${cur.status.replace(/_/g, " ")} study cannot be edited`, 409);
    return save(db, { ...cur, ...body } as CaseStudy);
  },

  send(db: MockCaseStudiesDb, id: string, contactName: string, contactEmail: string | null): CaseStudySent {
    const cur = find(db, id);
    if (cur.status === "draft") {
      const why = sendChecks(cur, contactName, contactEmail ?? "");
      if (why.length) throw bad(why[0]);
    }
    const token = `csa_sample${++db.seq}`;
    const study = move(db, cur, "sent_for_approval", { contact_name: contactName.trim(), contact_email: contactEmail?.trim() || null,
      sent_at: now(), link_expires_at: new Date(Date.now() + 14 * 86_400_000).toISOString(), change_request: null });
    db.tokens[token] = id;
    return { study, token, approval_path: `/settings/case-studies/approve?token=${token}` };
  },

  view(db: MockCaseStudiesDb, token: string): CaseStudyApprovalView {
    const s = byToken(db, token);
    return { id: s.id, who: s.who, title: s.title, summary: s.summary, anonymized: s.anonymized, plant_display_name: s.plant_display_name,
      metrics: s.metrics, contact_name: s.contact_name, link_expires_at: s.link_expires_at, notice: s.notice };
  },

  approve(db: MockCaseStudiesDb, token: string, body: CaseStudyApprove): CaseStudyAnswer {
    const s = byToken(db, token);
    const why = validateApproval(body, s.anonymized);
    if (why) throw bad(why);
    const t = now();
    const quote = body.quote_text?.trim() || null;
    delete db.tokens[token];
    const next = move(db, s, "approved", {
      approved_at: t, link_expires_at: null, quote_text: quote, quote_approved_at: quote ? t : null,
      quote_by: quote ? (s.anonymized ? body.approver_role.trim() : `${body.approver_name.trim()}, ${body.approver_role.trim()}`) : null,
      approval: { approver_name: body.approver_name.trim(), approver_role: body.approver_role.trim(), approved_at: t,
        plant_name_approved: body.plant_name_approved && !s.anonymized, shown_as: s.who, quote_given: !!quote },
    });
    return { status: next.status, message: "Approved. Thank you. The study is published only after this approval, and you can ask for it to be withdrawn at any time." };
  },

  requestChanges(db: MockCaseStudiesDb, token: string, name: string, note: string): CaseStudyAnswer {
    const s = byToken(db, token);
    if (!name.trim() || !note.trim()) throw bad("Enter your name and what to change.");
    delete db.tokens[token];
    const next = move(db, s, "draft", { link_expires_at: null, change_request: `${name.trim()}: ${note.trim()}` });
    return { status: next.status, message: "Thank you. Your changes were sent; nothing is published." };
  },

  publish(db: MockCaseStudiesDb, id: string): CaseStudy {
    const cur = find(db, id);
    if (cur.demo_data) throw bad("a study from demo data cannot be published", 409);
    return move(db, cur, "published", { published_at: now() });
  },

  withdraw(db: MockCaseStudiesDb, id: string): CaseStudy {
    const cur = find(db, id);
    for (const [k, v] of Object.entries(db.tokens)) if (v === id) delete db.tokens[k];
    return move(db, cur, "withdrawn", { withdrawn_at: now(), link_expires_at: null });
  },
};
