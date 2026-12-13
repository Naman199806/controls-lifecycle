/** Offline plans: same shapes and rules as the API (mirrored in ./logic), synthetic data, kept in memory for the
 *  session. Prices copy rules.pricing.PRICE_BOOK (a test keeps them equal). No payment anywhere. */
import { ApiError } from "../../lib/api/client";
import { DEMO_IMPACT, DEMO_IMPACT_STOPS } from "../impact/demo";
import { buildResultsView, type ResultsView } from "../impact/results-view";
import { DEMO_PILOT_WINDOWS } from "../../lib/mock/demo-line";
import {
  budgetYearStart, money, pilotEnd, planPrice, recommendPlan, resultsDue, suggestMet, termEnd, validatePicks, validateReferral,
  validateSign, validUntil,
} from "./logic";
import type {
  CriterionInfo, EvidenceIn, ItQuestionAdmin, ItReview, Plan, PlanCriterion, PlanDetail, PlantPlan, PilotStartIn, PriceBook, Pricing, Quote,
  QuoteIn, Referral, ReferralIn, SignIn,
} from "./types";

export const MOCK_BOOK: PriceBook = {
  first_line: 6000, extra_line: 3000, plant_cap: 12000, pilot_days: 30, pilot_results_day: 25, quote_valid_days: 60,
  currency: "USD", status_note: "Prices to test with design partners.",
};

export const MESSAGING = [
  "First line free for 30 days.",
  "Then first line $6,000 a year, each extra line $3,000; plant pricing after your pilot.",
  "Works alongside your CMMS: we read from it and never write back.",
];

export const CRITERIA: CriterionInfo[] = [
  { key: "discontinued_no_spare", label: "Flags at least 5 discontinued or end-of-life parts with no spare on the shelf", unit: "parts", direction: "at_least", default_target: 5, max_target: 10000, evidence_hint: "Line health report: discontinued parts with no spare" },
  { key: "mttr_repeat_faults", label: "Cuts mean time to repair on repeat faults by at least 20%", unit: "percent", direction: "at_least", default_target: 20, max_target: 100, evidence_hint: "Pilot tracker: MTTR baseline against now" },
  { key: "cited_rungs_check_out", label: "Every cited rung checks out: at least 100% of cited rungs confirmed by an engineer", unit: "percent", direction: "at_least", default_target: 100, max_target: 100, evidence_hint: "Engineer's check of the rungs the fault traces cited" },
  { key: "line_live_hours", label: "Line live, files in to first report, within 8 hours", unit: "hours", direction: "at_most", default_target: 8, max_target: 720, evidence_hint: "Onboarding checklist: time from first file to first report" },
  { key: "stop_hours_avoided", label: "Avoids at least 4 hours of unplanned stop, confirmed by the plant", unit: "hours", direction: "at_least", default_target: 4, max_target: 10000, evidence_hint: "Pilot tracker: a confirmed avoided stop" },
];

const TEMPLATES: Record<string, (t: number) => string> = {
  discontinued_no_spare: (t) => `Flags at least ${t} discontinued or end-of-life parts with no spare on the shelf`,
  mttr_repeat_faults: (t) => `Cuts mean time to repair on repeat faults by at least ${t}%`,
  cited_rungs_check_out: (t) => `Every cited rung checks out: at least ${t}% of cited rungs confirmed by an engineer`,
  line_live_hours: (t) => `Line live, files in to first report, within ${t} hours`,
  stop_hours_avoided: (t) => `Avoids at least ${t} hours of unplanned stop, confirmed by the plant`,
};

type PlantInfo = { id: string; name: string; lines: { id: string; name: string }[] };

export type MockPlansDb = {
  seq: number;
  today: string;
  plans: Plan[];
  criteria: Record<string, PlanCriterion[]>;
  quotes: Quote[];
  referrals: Record<string, Referral>;
  seeded: Set<string>;
  /** Brief 116: IT reviews by plan id, and their questions by review id. */
  reviews: Record<string, ItReview>;
  itQuestions: Record<string, ItQuestionAdmin[]>;
};

export function seedPlans(today = "2026-11-26"): MockPlansDb {
  return { seq: 1, today, plans: [], criteria: {}, quotes: [], referrals: {}, seeded: new Set(), reviews: {}, itQuestions: {} };
}

const bad = (msg: string, status = 422, code = "REQUEST_INVALID") => new ApiError(code, msg, status, null);
const id = (db: MockPlansDb, kind: string) => `0194${kind}00-0000-7000-8000-${String(db.seq++).padStart(12, "0")}`;

function crit(key: string, target: number): PlanCriterion {
  const info = CRITERIA.find((c) => c.key === key)!;
  return { key, label: TEMPLATES[key](target), unit: info.unit, direction: info.direction, target, observed: null,
    suggested_met: null, met: null, confirmed_by: null, confirmed_at: null, evidence: [], evidence_hint: info.evidence_hint };
}

function summary(cs: PlanCriterion[]) {
  const total = cs.length;
  const confirmed = cs.filter((c) => c.met !== null).length;
  const met = cs.filter((c) => c.met === true).length;
  const open = total - confirmed;
  const headline = total && met === total ? `All ${total} success criteria met and confirmed.`
    : `${met} of ${total} success criteria met and confirmed${open ? `; ${open} still to confirm.` : "."}`;
  return { total, confirmed, met, all_confirmed: total > 0 && open === 0, all_met: total > 0 && met === total, headline };
}

function startPilotIn(db: MockPlansDb, plant: PlantInfo, body: PilotStartIn): PlanDetail {
  const bad1 = validatePicks(body.criteria, CRITERIA);
  if (bad1) throw bad(bad1);
  if (db.plans.some((p) => p.plant_id === plant.id && p.kind === "pilot" && (p.status === "active" || p.status === "proposed")))
    throw bad("This plant already has a pilot running; end it before starting another.", 409, "STORE_INVALID_TRANSITION");
  const line = plant.lines.find((l) => l.id === body.line_id);
  if (!line) throw bad("line not found", 404, "STORE_NOT_FOUND");
  const start = body.start_date || db.today;
  const plan: Plan = { id: id(db, "a1"), plant_id: plant.id, line_id: line.id, kind: "pilot", lines: 1, start_date: start,
    end_date: pilotEnd(start), status: "active", amount: 0, currency: "USD", calculator_version: "pricing-1.0",
    fiscal_year_start_month: body.fiscal_year_start_month, created_at: `${start}T09:00:00Z` };
  db.plans.push(plan);
  db.criteria[plan.id] = body.criteria.map((p) => crit(p.key, p.target ?? CRITERIA.find((c) => c.key === p.key)!.default_target));
  return detail(db, plant, plan);
}

function detail(db: MockPlansDb, plant: PlantInfo, plan: Plan): PlanDetail {
  const cs = db.criteria[plan.id] ?? [];
  return { plan, plant_name: plant.name, line_name: plant.lines.find((l) => l.id === plan.line_id)?.name ?? null,
    criteria: structuredClone(cs), summary: summary(cs), results_due: plan.kind === "pilot" ? resultsDue(plan.start_date) : null,
    referral: db.referrals[plant.id] ?? null };
}

// Brief 167: Results reads the same MTTR the line Overview shows (rules.impact, the pilot against its baseline).
const MTTR_B = DEMO_IMPACT.baseline.mttr_minutes ?? 0;
const MTTR_P = DEMO_IMPACT.pilot.mttr_minutes ?? 0;
const MTTR_DROP_PCT = MTTR_B > 0 ? Math.round(((MTTR_B - MTTR_P) / MTTR_B) * 100) : 0;
const MTTR_EVIDENCE = `MTTR ${MTTR_B} min in the 30 days before the pilot (${DEMO_PILOT_WINDOWS.baseline_text}), ${MTTR_P} min in the pilot (${DEMO_PILOT_WINDOWS.pilot_text}): ${MTTR_DROP_PCT}% lower`;

/** A pilot already running on the plant's first line, day 25, one criterion with evidence and confirmed. */
function seedPlant(db: MockPlansDb, plant: PlantInfo) {
  if (db.seeded.has(plant.id) || !plant.lines.length) return;
  db.seeded.add(plant.id);
  const d = startPilotIn(db, plant, { line_id: plant.lines[0].id, start_date: "2026-11-02", fiscal_year_start_month: 1,
    criteria: [{ key: "discontinued_no_spare", target: 10 }, { key: "mttr_repeat_faults", target: 20 }, { key: "cited_rungs_check_out" }] });
  mockPlans.evidence(db, plant, d.plan.id, "discontinued_no_spare", { text: "Line health report: 14 discontinued or end-of-life parts with no spare on the shelf", value: 14, ref: "pilot_result:sample" });
  mockPlans.confirm(db, plant, d.plan.id, "discontinued_no_spare", true);
  mockPlans.evidence(db, plant, d.plan.id, "mttr_repeat_faults", { text: MTTR_EVIDENCE, value: MTTR_DROP_PCT });
  // Brief 116: IT approved on 4 Jan after two questions, so day 1 is 4 Jan.
  const rid = id(db, "c3");
  db.reviews[d.plan.id] = { id: rid, plan_id: d.plan.id, status: "approved", reviewer_name: "Ida Kowalski (plant IT)",
    reviewer_email: "ida.kowalski@plant.example", approved_on: "2026-11-02", clock_start: "2026-11-02", not_needed: false,
    notes: "Collector reviewed with OT security.", pack_sent_at: "2026-12-29T15:00:00Z", decided_at: "2027-01-04T08:40:00Z",
    link_expires_at: "2027-01-12T15:00:00Z" };
  db.itQuestions[rid] = [
    { id: id(db, "d4"), question: "Does the collector need an inbound firewall rule into the OT network?", asked_by_name: "Ida Kowalski",
      asked_by_email: "ida.kowalski@plant.example", asked_at: "2026-12-30T09:12:00Z",
      answer: "No. It connects out over HTTPS 443 to the API only and listens on no port.", answered_by: "Pat Moreno",
      answered_at: "2026-12-30T11:02:00Z", doc_links: ["docs/security/data-flow.md", "docs/security/read-only.md"] },
    { id: id(db, "d4"), question: "Which OPC UA rights does the service account need?", asked_by_name: "Ida Kowalski",
      asked_by_email: "ida.kowalski@plant.example", asked_at: "2027-01-02T14:30:00Z",
      answer: "Read, browse and subscribe on the mapped nodes. The collector refuses to run if the user could write one.",
      answered_by: "Pat Moreno", answered_at: "2027-01-03T08:15:00Z", doc_links: ["docs/security/read-only.md"] },
  ];
}

function findPlan(db: MockPlansDb, planId: string): Plan {
  const p = db.plans.find((x) => x.id === planId);
  if (!p) throw bad(`plan ${planId} not found`, 404, "STORE_NOT_FOUND");
  return p;
}

function editCrit(db: MockPlansDb, planId: string, key: string, fn: (c: PlanCriterion) => PlanCriterion): PlanCriterion {
  findPlan(db, planId);
  const list = db.criteria[planId] ?? [];
  const i = list.findIndex((c) => c.key === key);
  if (i < 0) throw bad(`criterion ${key} not agreed`, 404, "STORE_NOT_FOUND");
  list[i] = fn(list[i]);
  return structuredClone(list[i]);
}

export const mockPlans = {
  /** Sample data: the demo line's synthetic stop log through the same arrangement the API uses. */
  results(db: MockPlansDb, plant: PlantInfo, planId: string): ResultsView | null {
    const d = mockPlans.plan(db, plant, planId);
    if (d.plan.kind !== "pilot" || !d.plan.line_id) return null;
    return buildResultsView({ planId, plantName: d.plant_name, lineName: d.line_name, sample: true, result: DEMO_IMPACT, stops: DEMO_IMPACT_STOPS,
      label: () => ({ href: `/lines/${d.plan.line_id}/kpis` }) });
  },
  pricing(lines: number): Pricing {
    return { messaging: MESSAGING, book: MOCK_BOOK, lines, recommended: recommendPlan(MOCK_BOOK, lines),
      plans: (["pilot", "line", "plant"] as const).map((k) => planPrice(MOCK_BOOK, k, k === "pilot" ? 1 : lines)),
      criteria: CRITERIA, calculator_version: "pricing-1.0", source: "Racklore price book (sample)" };
  },
  plantPlan(db: MockPlansDb, plant: PlantInfo): PlantPlan {
    seedPlant(db, plant);
    const plans = db.plans.filter((p) => p.plant_id === plant.id);
    const live = plans.filter((p) => p.status === "active" || p.status === "proposed");
    const n = Math.max(plant.lines.length, 1);
    const ref = db.referrals[plant.id] ?? null;
    return { plant_id: plant.id, plant_name: plant.name, lines: plant.lines.length,
      current: (live.length ? live : plans).at(-1) ?? null, plans: structuredClone(plans),
      quotes: structuredClone(db.quotes.filter((q) => q.plant_id === plant.id)), referral: ref,
      integrator_link: "https://racklore.ai/integrators.html",
      referral_link: ref?.code ? `https://racklore.ai/?ref=${ref.code}#waitlist` : null,
      security_link: "https://racklore.ai/security.html", messaging: MESSAGING, book: MOCK_BOOK,
      recommended: recommendPlan(MOCK_BOOK, n), prices: this.pricing(n).plans };
  },
  startPilot: startPilotIn,
  plan: (db: MockPlansDb, plant: PlantInfo, planId: string) => detail(db, plant, findPlan(db, planId)),
  evidence(db: MockPlansDb, _plant: PlantInfo, planId: string, key: string, body: EvidenceIn): PlanCriterion {
    if (!body.text.trim()) throw bad("Describe the evidence.");
    return editCrit(db, planId, key, (c) => {
      const observed = body.value ?? c.observed;
      return { ...c, observed, suggested_met: suggestMet(c.direction, c.target, observed),
        evidence: [...c.evidence, { text: body.text.trim(), value: body.value ?? null, ref: body.ref ?? null, added_at: `${db.today}T09:00:00Z` }] };
    });
  },
  confirm: (db: MockPlansDb, _plant: PlantInfo, planId: string, key: string, met: boolean | null) =>
    editCrit(db, planId, key, (c) => ({ ...c, met, confirmed_at: met === null ? null : `${db.today}T10:00:00Z`,
      confirmed_by: met === null ? null : "0194aa00-0000-7000-8000-00000000aaaa" })),
  quote(db: MockPlansDb, plant: PlantInfo, planId: string, body: QuoteIn): Quote {
    const plan = findPlan(db, planId);
    const n = Math.max(plant.lines.length, 1);
    const lines = body.lines ?? n;
    if (lines > n) throw bad(`This plant has ${plant.lines.length} lines; quote at most that many`);
    const kind = body.kind ?? recommendPlan(MOCK_BOOK, lines);
    const qLines = kind === "plant" ? n : lines;
    const start = body.start_date || budgetYearStart(db.today, body.fiscal_year_start_month ?? plan.fiscal_year_start_month);
    if (start < db.today) throw bad("the start date cannot be before the quote date");
    const price = planPrice(MOCK_BOOK, kind, qLines);
    const perLine = planPrice(MOCK_BOOK, "line", qLines).amount;
    const plantAmount = planPrice(MOCK_BOOK, "plant", qLines).amount;
    const compare = kind === "plant" ? [`Plant plan: ${money(price.amount)} a year for every line. Per line, these ${qLines} lines would be ${money(perLine)} a year.`]
      : plantAmount < perLine ? [`A plant plan for these ${qLines} lines would be ${money(plantAmount)} a year (per line: ${money(perLine)}).`] : [];
    const q: Quote = { id: id(db, "b2"), plant_id: plant.id, plan_id: planId,
      number: `Q-${db.today.replaceAll("-", "")}-${String(db.seq).padStart(6, "0").slice(-6).toUpperCase()}`, kind, lines: qLines,
      amount: price.amount, currency: "USD", issued_on: db.today, start_date: start, end_date: termEnd(start),
      valid_until: validUntil(db.today), items: price.items, notes: [MESSAGING[0], ...compare,
        "Annual subscription, invoiced at the start date. No payment is taken by this quote or in the app."],
      price_note: MOCK_BOOK.status_note, pdf_ref: null, status: "issued", signed_by_name: null, signed_on: null,
      calculator_version: "pricing-1.0" };
    db.quotes.push(q);
    return structuredClone(q);
  },
  sign(db: MockPlansDb, quoteId: string, body: SignIn): Quote {
    const q = db.quotes.find((x) => x.id === quoteId);
    if (!q) throw bad("quote not found", 404, "STORE_NOT_FOUND");
    if (q.status !== "issued") throw bad(`a ${q.status} quote cannot be signed`, 409, "STORE_INVALID_TRANSITION");
    const err = validateSign(body.signed_by_name, body.signed_on, q.issued_on);
    if (err) throw bad(err);
    Object.assign(q, { status: "signed", signed_by_name: body.signed_by_name.trim(), signed_on: body.signed_on });
    return structuredClone(q);
  },
  referral(db: MockPlansDb, plantId: string, body: ReferralIn | null): Referral | null {
    if (body === null) { delete db.referrals[plantId]; return null; }
    const err = validateReferral(body.integrator, body.code ?? "");
    if (err) throw bad(err);
    const r: Referral = { integrator: body.integrator.trim().replace(/\s+/g, " "), code: body.code?.trim() || null,
      status: db.referrals[plantId]?.status ?? "referred", created_at: `${db.today}T09:00:00Z` };
    db.referrals[plantId] = r;
    return r;
  },
};
