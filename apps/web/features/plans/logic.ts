/** Pure helpers for Settings > Plan. Prices and "meets the target" come from rules.pricing on the API; the
 *  mirrors below (linePrice, planPrice, budgetYearStart, suggestMet) serve the offline sample only and a test keeps
 *  them equal to the API's examples. */
import type {
  CriterionInfo, CriterionPick, PaidKind, PlanCriterion, PlanKind, PlanPrice, PlanStatus, PriceBook, QuoteStatus,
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
