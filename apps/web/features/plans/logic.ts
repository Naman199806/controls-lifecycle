/** Pure helpers for Settings > Plan. Prices and "meets the target" come from rules.pricing on the API; the
 *  mirrors below (linePrice, planPrice, budgetYearStart, suggestMet) serve the offline sample only and a test keeps
 *  them equal to the API's examples. */
import type {
  CriterionInfo, CriterionPick, ItReviewPublic, PaidKind, PilotClock, PilotStage, PlanCriterion, PlanKind, PlanPrice,
  PlanStatus, PriceBook, QuoteStatus, ReviewStatus,
} from "./types";

type Tone = "neutral" | "accent" | "success" | "danger" | "info";

export const KIND_LABEL: Record<PlanKind, string> = { pilot: "Free pilot", line: "Per line", plant: "Whole plant" };

const PLAN_STATUS: Record<PlanStatus, { label: string; tone: Tone }> = {
  proposed: { label: "Proposed", tone: "neutral" },
  active: { label: "Active", tone: "success" },
  ended: { label: "Ended", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};
const QUOTE_STATUS: Record<QuoteStatus, { label: string; tone: Tone }> = {
  issued: { label: "Issued", tone: "info" },
  signed: { label: "Signed", tone: "success" },
  declined: { label: "Declined", tone: "neutral" },
  withdrawn: { label: "Withdrawn", tone: "neutral" },
};

export const planStatusBadge = (s: PlanStatus) => PLAN_STATUS[s] ?? { label: s, tone: "neutral" as const };
export const quoteStatusBadge = (s: QuoteStatus) => QUOTE_STATUS[s] ?? { label: s, tone: "neutral" as const };

export function money(v: number, currency = "USD"): string {
  const n = Math.abs(v).toLocaleString("en-US");
  return `${v < 0 ? "-" : ""}${currency === "USD" ? `$${n}` : `${n} ${currency}`}`;
}

export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
  "October", "November", "December"];

/** "4 Jan 2027" from an ISO date, in UTC so the day never shifts. */
export function dateLabel(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

const iso = (d: Date) => d.toISOString().slice(0, 10);
const utc = (s: string) => new Date(`${s.slice(0, 10)}T00:00:00Z`);
const addDays = (s: string, n: number) => { const d = utc(s); d.setUTCDate(d.getUTCDate() + n); return iso(d); };

/** Days from `today` to `until` (negative once past). */
export function daysUntil(until: string, today: string): number {
  return Math.round((utc(until).getTime() - utc(today).getTime()) / 86_400_000);
}

/** The pilot day number (day 1 is the start), clamped to the pilot. */
export function pilotDay(start: string, today: string, days = 30): number {
  return Math.min(Math.max(-daysUntil(start, today) + 1, 0), days);
}

// ---- mirrors of rules.pricing (offline sample only) -------------------------------------------------

export function linePrice(book: PriceBook, lines: number): number {
  return book.first_line + (lines - 1) * book.extra_line;
}

export function planPrice(book: PriceBook, kind: PlanKind, lines: number): PlanPrice {
  if (kind === "pilot") {
    return { kind, lines: 1, list_amount: 0, amount: 0, cap_applied: false, currency: book.currency,
      items: [{ label: `Pilot: one line for ${book.pilot_days} days`, quantity: 1, unit_price: 0, amount: 0 }] };
  }
  const listed = linePrice(book, lines);
  const items = [{ label: "First line", quantity: 1, unit_price: book.first_line, amount: book.first_line }];
  if (lines > 1) items.push({ label: "Extra lines", quantity: lines - 1, unit_price: book.extra_line, amount: (lines - 1) * book.extra_line });
  const capped = kind === "plant" && listed > book.plant_cap;
  if (capped) items.push({ label: `Plant cap (${money(book.plant_cap)} a year)`, quantity: 1, unit_price: book.plant_cap - listed, amount: book.plant_cap - listed });
  return { kind, lines, items, list_amount: listed, amount: kind === "plant" ? Math.min(listed, book.plant_cap) : listed,
    cap_applied: capped, currency: book.currency };
}

export const recommendPlan = (book: PriceBook, lines: number): PaidKind => (linePrice(book, lines) > book.plant_cap ? "plant" : "line");

export function budgetYearStart(today: string, month: number): string {
  const y = Number(today.slice(0, 4));
  const thisYear = `${y}-${String(month).padStart(2, "0")}-01`;
  return thisYear > today.slice(0, 10) ? thisYear : `${y + 1}-${String(month).padStart(2, "0")}-01`;
}

export function termEnd(start: string): string {
  const [y, m, d] = start.split("-").map(Number);
  const next = m === 2 && d === 29 ? `${y + 1}-03-01` : `${y + 1}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  return addDays(next, -1);
}

export const pilotEnd = (start: string, days = 30) => addDays(start, days - 1);
export const resultsDue = (start: string, day = 25) => addDays(start, day - 1);
export const validUntil = (issued: string, days = 60) => addDays(issued, days);

export function suggestMet(direction: string, target: number, observed: number | null | undefined): boolean | null {
  if (observed == null) return null;
  return direction === "at_most" ? observed <= target : observed >= target;
}

// ---- criteria --------------------------------------------------------------------------------------

/** The person's state first: confirmed met / not met, then what the fixed comparison suggests. */
export function criterionState(c: PlanCriterion): { label: string; tone: Tone; hint: string } {
  if (c.met === true) return { label: "Met · confirmed", tone: "success", hint: "A person at the plant confirmed it." };
  if (c.met === false) return { label: "Not met · confirmed", tone: "danger", hint: "A person at the plant confirmed it." };
  if (c.suggested_met === true) return { label: "Meets the target · to confirm", tone: "info", hint: "Rule check of the evidence against the target. A person confirms." };
  if (c.suggested_met === false) return { label: "Below the target · to confirm", tone: "accent", hint: "Rule check of the evidence against the target. A person confirms." };
  return { label: "No evidence yet", tone: "neutral", hint: c.evidence_hint };
}

export function targetLabel(c: { target: number; unit: string; direction: string }): string {
  const unit = c.unit === "percent" ? "%" : ` ${c.unit}`;
  return `${c.direction === "at_most" ? "at most" : "at least"} ${c.target}${unit}`;
}

/** Client-side check of the picked criteria (the API checks again). Returns a message or null. */
export function validatePicks(picks: CriterionPick[], catalog: CriterionInfo[]): string | null {
  if (picks.length < 2 || picks.length > 3) return "Pick 2 or 3 success criteria.";
  for (const p of picks) {
    const info = catalog.find((c) => c.key === p.key);
    if (!info) return `Unknown criterion ${p.key}.`;
    const t = p.target ?? info.default_target;
    if (!Number.isFinite(t) || t <= 0 || t > info.max_target) return `${info.label.split(" ").slice(0, 3).join(" ")}…: target must be above 0 and at most ${info.max_target}.`;
  }
  return null;
}

export function validateSign(name: string, date: string, issuedOn: string): string | null {
  if (!name.trim()) return "Enter the name of the person who signed.";
  if (name.trim().length > 120) return "The name is at most 120 characters.";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return "Enter the date it was signed.";
  if (date < issuedOn) return "The order form cannot be signed before the quote was issued.";
  return null;
}

export const REFERRAL_CODE = /^[A-Za-z0-9-]{3,40}$/;

export function validateReferral(integrator: string, code: string): string | null {
  if (!integrator.trim()) return "Enter the integrator's company name.";
  if (code.trim() && !REFERRAL_CODE.test(code.trim())) return "A referral code is 3 to 40 letters, digits or dashes.";
  return null;
}

export const resultsPdfPath = (planId: string, cobrand = false) =>
  `/plans/${encodeURIComponent(planId)}/results.pdf${cobrand ? "?cobrand=true" : ""}`;
export const quotePdfPath = (quoteId: string) => `/quotes/${encodeURIComponent(quoteId)}/pdf`;
export const orderFormPath = (quoteId: string) => `/quotes/${encodeURIComponent(quoteId)}/order-form.pdf`;

// ---- brief 116: the pilot clock and the IT review ----------------------------------------------------


/** The pilot's stages in order (cancelled is shown as a badge, not a step). */
export const STAGE_STEPS: { key: PilotStage; label: string }[] = [
  { key: "proposed", label: "Proposed" },
  { key: "it_review", label: "IT review" },
  { key: "active", label: "Active" },
  { key: "results", label: "Results" },
  { key: "decision", label: "Decision" },
];

export function stageSteps(stage: PilotStage): { key: PilotStage; label: string; state: "done" | "current" | "todo" }[] {
  const at = STAGE_STEPS.findIndex((s) => s.key === stage);
  return STAGE_STEPS.map((s, i) => ({ ...s, state: at < 0 ? "todo" : i < at ? "done" : i === at ? "current" : "todo" }));
}

const REVIEW: Record<ReviewStatus, { label: string; tone: Tone }> = {
  not_started: { label: "Not sent", tone: "neutral" },
  pack_sent: { label: "Pack sent", tone: "info" },
  questions: { label: "Questions open", tone: "accent" },
  approved: { label: "Approved", tone: "success" },
  declined: { label: "Declined", tone: "danger" },
};
export const reviewBadge = (s: ReviewStatus | null | undefined) =>
  (s ? REVIEW[s] : null) ?? { label: "Not sent", tone: "neutral" as const };

/** "Day 25 of 30 · 6 days left", or why there is no clock yet. */
export function clockLine(c: PilotClock): string {
  if (!c.clock_started || c.stage === "cancelled") return c.stage === "cancelled" ? "Cancelled" : "Clock not started";
  if (c.stage === "decision") return "Pilot over";
  const left = c.days_left ?? 0;
  return `Day ${c.day ?? 0} of ${c.pilot_days} · ${left} day${left === 1 ? "" : "s"} left`;
}

/** Plant pricing is offered after the pilot: before then the price list shows the pilot and per-line prices only. */
export function visiblePrices<T extends { kind: string }>(prices: T[], clock: PilotClock | null | undefined): T[] {
  return clock?.stage === "decision" ? prices : prices.filter((p) => p.kind !== "plant");
}

/** Offline mirror of rules.pricing.pilot_clock (a test keeps it equal to the API's examples). */
export function pilotClock(o: { planId: string; planStatus: string; review: ReviewStatus | null; clockStart: string | null;
  today: string; fiscalMonth?: number; days?: number; resultsDay?: number }): PilotClock {
  const days = o.days ?? 30;
  const resultsDay = o.resultsDay ?? 25;
  const base = { plan_id: o.planId, stages: STAGE_STEPS.map((s) => s.key), review_status: o.review, pilot_days: days,
    start: null, end: null, results_due: null, day: null, days_left: null, budget_year_start: null };
  const label = (s: PilotStage) => STAGE_STEPS.find((x) => x.key === s)?.label ?? "Cancelled";
  if (o.planStatus === "cancelled")
    return { ...base, stage: "cancelled", stage_label: "Cancelled", clock_started: o.clockStart !== null, message: "This pilot was cancelled." };
  if (!o.clockStart) {
    if (o.review === "declined")
      return { ...base, stage: "it_review", stage_label: label("it_review"), clock_started: false,
        message: "Your IT reviewer declined. The pilot clock has not started; answer their questions and send the pack again." };
    const stage: PilotStage = o.review === "pack_sent" || o.review === "questions" ? "it_review" : "proposed";
    return { ...base, stage, stage_label: label(stage), clock_started: false,
      message: `The ${days}-day clock starts when IT approves the security pack, or when you say no review is needed.` };
  }
  const start = o.clockStart;
  const end = pilotEnd(start, days);
  const due = resultsDue(start, resultsDay);
  const fy = budgetYearStart(end, o.fiscalMonth ?? 1);
  const dates = { ...base, clock_started: true, start, end, results_due: due, budget_year_start: fy };
  if (o.planStatus === "ended" || o.today > end)
    return { ...dates, stage: "decision", stage_label: label("decision"), days_left: 0,
      message: `The pilot is over. Decide with the results; a paid plan would start ${dateLabel(fy)}, the start of your next budget year.` };
  const day = Math.max(-daysUntil(start, o.today) + 1, 0);
  const left = Math.min(daysUntil(end, o.today) + 1, days);
  const s = left === 1 ? "" : "s";
  if (o.today >= due)
    return { ...dates, stage: "results", stage_label: label("results"), day, days_left: left,
      message: `Day ${day} of ${days}: the results report is ready for your budget holder. ${left} day${s} left.` };
  return { ...dates, stage: "active", stage_label: label("active"), day: day || null, days_left: left,
    message: `Day ${day} of ${days}, ${left} day${s} left. Results report on ${dateLabel(due)} (day ${resultsDay}).` };
}

export const EMAIL = /^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{1,63}$/;
export const DOC_LINK = /^(docs\/[A-Za-z0-9_./-]{1,200}\.md|https:\/\/racklore\.ai\/[A-Za-z0-9_./#?=&-]{0,200})$/;
/** Documents an answer can point at (the security pack, brief 111). */
export const PACK_DOCS: { path: string; label: string }[] = [
  { path: "docs/security/data-flow.md", label: "Data flow" },
  { path: "docs/security/read-only.md", label: "Read-only proof" },
  { path: "docs/security/data-inventory.md", label: "What is stored where" },
  { path: "docs/security/sub-processors.md", label: "Sub-processors" },
  { path: "docs/security/retention-and-deletion.md", label: "Export and deletion" },
  { path: "docs/security/encryption.md", label: "Encryption" },
  { path: "docs/security/sso.md", label: "Sign-in and SSO" },
  { path: "docs/security/questionnaire.md", label: "Security questionnaire" },
];
export const docLabel = (path: string) => PACK_DOCS.find((d) => d.path === path)?.label ?? path;

export function validateEmail(v: string | null | undefined): string | null {
  const s = (v ?? "").trim();
  return s && !EMAIL.test(s) ? "That is not an email address." : null;
}

export function validateAsk(question: string, name: string, email = ""): string | null {
  if (!question.trim()) return "Write your question.";
  if (question.trim().length > 2000) return "A question is at most 2,000 characters.";
  if (!name.trim()) return "Enter your name, so the plant knows who asked.";
  return validateEmail(email);
}

export function validateDecision(decision: "approved" | "declined", name: string, notes: string, ticked: string[],
  all: string[]): string | null {
  if (!name.trim()) return decision === "approved" ? "Approve with your name." : "Decline with your name.";
  if (decision === "approved" && all.some((k) => !ticked.includes(k))) return "Tick every checklist item before you approve, or ask a question first.";
  if (decision === "declined" && !notes.trim()) return "Say why you decline, so the plant can answer it.";
  return null;
}

/** The reviewer's full link on this web app. */
export const itReviewUrl = (origin: string, link: string) => `${origin.replace(/\/$/, "")}${link}`;
export const isReviewToken = (t: string) => /^[0-9a-f]{32}\.[0-9]{9,11}\.[0-9a-f]{64}$/.test(t);
/** Can the reviewer still act on the page? */
export const reviewOpen = (v: Pick<ItReviewPublic, "status">) => v.status === "pack_sent" || v.status === "questions";
