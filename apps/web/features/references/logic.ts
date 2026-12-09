/** Reference stories (brief 119): the same fixed rules as store.references, so the screen can say why a story
 *  cannot move on before the API refuses it. The API stays the authority. */
import type { ReferenceCallIn, Story, StoryMetric, StoryStatus, Program } from "./types";

/** The design-partner program, word for word services/api/src/api/routes/references.py (a test checks it). */
export const PROGRAM: Program = {
  title: "Design-partner program",
  you_get: [
    "A free 30-day pilot on one line.",
    "A discounted first year if you go ahead, written on the order form.",
    "A direct line to the founder during the pilot and the first year.",
  ],
  we_ask: [
    "Feedback during the pilot: what works, what does not, what is missing.",
    "A reference call now and then, arranged by the founder, at most as often as you set.",
    "A one-page story from your confirmed pilot results, anonymised unless you choose otherwise.",
  ],
  promises: [
    "Nothing is published until a person at your plant approves it with their name.",
    "Every number in the story comes from a result your plant confirmed.",
    "You can withdraw the story at any time; it is removed everywhere.",
    "Prospects never get your contact details; the founder sets up each call with you first.",
  ],
};

export const MOVES: Record<StoryStatus, StoryStatus[]> = {
  draft: ["plant_review", "withdrawn"],
  plant_review: ["draft", "approved", "withdrawn"],
  approved: ["withdrawn"],
  withdrawn: [],
};

export const canMove = (from: StoryStatus, to: StoryStatus) => MOVES[from].includes(to);
export const editable = (s: StoryStatus) => s === "draft" || s === "plant_review";

const NUM = /\d[\d,]*(?:\.\d+)?/g;
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function numbersIn(text: string): string[] {
  return [...(text ?? "").matchAll(NUM)].map((m) => m[0].replace(/[,.]+$/, ""));
}

function norm(n: string): string {
  let v = n.replace(/,/g, "");
  if (v.includes(".")) v = v.replace(/0+$/, "").replace(/\.$/, "");
  return v || "0";
}

function fmtNum(v: number): string {
  return Number.isInteger(v) ? String(v) : String(Math.round(v * 100) / 100);
}

export function allowedNumbers(metrics: StoryMetric[]): Set<string> {
  const out = new Set<string>();
  for (const m of metrics) {
    for (const v of [m.value, m.target]) if (v !== null && v !== undefined) out.add(norm(fmtNum(v)));
    for (const n of numbersIn(m.label)) out.add(norm(n));
  }
  return out;
}

/** Numbers in the words that no confirmed fact carries. Empty = fine. */
export function unbackedNumbers(text: string, metrics: StoryMetric[]): string[] {
  const ok = allowedNumbers(metrics);
  return numbersIn(text).filter((n) => !ok.has(norm(n)));
}

/** Why the story cannot be sent for review ("submit") or approved ("approve"). Empty = it can. */
export function storyChecks(s: Story, step: "submit" | "approve"): string[] {
  const out: string[] = [];
  if (!s.title.trim()) out.push("Give the story a title.");
  if (!s.found.trim()) out.push("Say what Racklore found before sending the story for review.");
  if (s.quote && !s.quote_by) out.push("A quote needs who said it (a role, e.g. Maintenance manager).");
  for (const [field, text] of [["title", s.title], ["problem", s.problem], ["found", s.found], ["quote", s.quote ?? ""]] as const) {
    const bad = unbackedNumbers(text, s.metrics);
    if (bad.length) out.push(`The number ${bad[0]} in the ${field} is not in a confirmed pilot result.`);
  }
  if (step === "approve") {
    if (s.anonymised && !s.anonymised_label?.trim()) out.unshift("Add the anonymised label, e.g. \"Tier 1 automotive supplier, Ohio\".");
    if (!s.anonymised && !s.display_name?.trim()) out.unshift("Add the company name the plant wants shown.");
  }
  return out;
}

export function validateApprove(name: string): string | null {
  return name.trim() ? (name.trim().length > 120 ? "At most 120 characters." : null)
    : "Enter the name of the person approving the story.";
}

export function validateCall(c: ReferenceCallIn): string | null {
  if (!c.contact_name.trim() || !c.contact_role.trim()) return "Who can be called: a name and a role.";
  if (!c.consent_by_name.trim()) return "Enter the name of the person giving consent.";
  if (!c.availability.trim()) return "Say when calls suit (days and times).";
  if (c.contact_email && !EMAIL.test(c.contact_email.trim())) return "The contact email is not a valid address.";
  if (!(c.max_calls_per_quarter >= 1 && c.max_calls_per_quarter <= 12)) return "Calls a quarter: 1 to 12.";
  return null;
}

export function metricLine(m: StoryMetric): string {
  const v = m.value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  const base = m.unit ? `${v} ${m.unit}` : v;
  return m.target !== null && m.target !== undefined ? `${base} (target ${m.target.toLocaleString("en-US")}, ${m.met ? "met" : "not met"})` : base;
}

export function sourceLabel(source: string): string {
  const kind = source.split(":")[0];
  return kind === "pilot_result" ? "Confirmed pilot result" : kind === "pilot_criteria" ? "Confirmed success criterion"
    : kind === "plan" ? "Pilot plan dates" : "Source";
}

export function statusBadge(s: StoryStatus): { tone: "neutral" | "info" | "success" | "accent"; label: string } {
  switch (s) {
    case "draft": return { tone: "neutral", label: "Draft" };
    case "plant_review": return { tone: "info", label: "With the plant for review" };
    case "approved": return { tone: "success", label: "Published" };
    default: return { tone: "accent", label: "Withdrawn" };
  }
}

/** "2027-01-04" is a calendar date (no time zone): shown as Jan 4, 2027 everywhere. Timestamps use local time. */
export function dateLabel(iso: string | null): string {
  if (!iso) return "";
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const d = day ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3])) : new Date(iso);
  return d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
}
