/** Case studies (brief 136): the same fixed rules as rules.case_study, so the screen can say why a study cannot move
 *  on before the API refuses it. The API stays the authority. */
import type { CaseStudy, CaseStudyApprove, CaseStudyMetric, CaseStudyStatus, CaseStudyWindow } from "./types";

export const MOVES: Record<CaseStudyStatus, CaseStudyStatus[]> = {
  draft: ["sent_for_approval", "withdrawn"],
  sent_for_approval: ["approved", "draft", "withdrawn"],
  approved: ["published", "withdrawn"],
  published: ["withdrawn"],
  withdrawn: [],
};

export const canMove = (from: CaseStudyStatus, to: CaseStudyStatus) => MOVES[from].includes(to);
export const DEFAULT_LABEL = "A manufacturing plant";
export const APPROVAL_PATH = "/settings/case-studies/approve";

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

const fmt = (v: number) => norm(Math.abs(v).toFixed(2));

function days(w: CaseStudyWindow): number {
  const a = Date.UTC(+w.start.slice(0, 4), +w.start.slice(5, 7) - 1, +w.start.slice(8, 10));
  const b = Date.UTC(+w.end.slice(0, 4), +w.end.slice(5, 7) - 1, +w.end.slice(8, 10));
  return Math.round((b - a) / 86_400_000) + 1;
}

/** Numbers a study's words may use: every shown value, before and after, a percent change, window days and years. */
export function allowedNumbers(metrics: CaseStudyMetric[]): Set<string> {
  const out = new Set<string>();
  for (const m of metrics) {
    for (const v of [m.value, m.before, m.after]) if (v !== null && v !== undefined && Number.isFinite(v)) out.add(fmt(v));
    if (m.before && m.after !== null && m.after !== undefined) out.add(fmt(Math.round((Math.abs(m.before - m.after) / Math.abs(m.before)) * 100)));
    for (const w of [m.window, m.before_window]) {
      if (!w) continue;
      out.add(String(days(w)));
      out.add(w.start.slice(0, 4));
      out.add(w.end.slice(0, 4));
    }
  }
  return out;
}

export function unbackedNumbers(text: string, metrics: CaseStudyMetric[]): string[] {
  const ok = allowedNumbers(metrics);
  return numbersIn(text).filter((n) => !ok.has(norm(n)));
}

/** Why a draft cannot be sent to the plant yet. Empty = it can. (Plant-name checks need the names: the API does them.) */
export function sendChecks(s: CaseStudy, contactName: string, contactEmail: string): string[] {
  const out: string[] = [];
  if (!s.title.trim()) out.push("Give the study a title.");
  for (const [field, text] of [["title", s.title], ["summary", s.summary]] as const) {
    const bad = unbackedNumbers(text, s.metrics);
    if (bad.length) out.push(`The number ${bad[0]} in the ${field} is not a measured result.`);
  }
  if (s.anonymized && s.anonymized_label.trim().length < 3) out.push("Add the anonymized label, e.g. \"A packaging plant in the Southeast\".");
  if (!s.anonymized && !s.plant_display_name?.trim()) out.push("Add the name the plant would be shown as.");
  if (!contactName.trim()) out.push("Enter who at the plant approves it.");
  if (contactEmail.trim() && !EMAIL.test(contactEmail.trim())) out.push("The contact email is not a valid address.");
  return out;
}

export function validateApproval(f: CaseStudyApprove, anonymized: boolean): string | null {
  if (!f.approver_name.trim()) return "Enter your name.";
  if (!f.approver_role.trim()) return "Enter your role.";
  if ((f.quote_text ?? "").length > 600) return "The quote is at most 600 characters.";
  if (!anonymized && !f.plant_name_approved) return "This study shows your plant's name: tick the box to approve that, or ask for changes.";
  return null;
}

const num = (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 2 });

/** "6 to 2 hours (-4)" for a before/after result, else "14 parts". Same as the PDF. */
export function metricValue(m: CaseStudyMetric): string {
  if (m.before !== null && m.before !== undefined && m.after !== null && m.after !== undefined) {
    return `${num(m.before)} to ${num(m.after)} ${m.unit} (${m.value > 0 ? "+" : ""}${num(m.value)})`;
  }
  return `${num(m.value)} ${m.unit}`.trim();
}

/** "2027-01-04" is a calendar date (no time zone): shown as Jan 4, 2027 everywhere. Timestamps use local time. */
export function dateLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const d = day ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3])) : new Date(iso);
  return d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
}

export function windowLabel(m: CaseStudyMetric): string {
  const w = (x?: CaseStudyWindow | null) => (x ? `${dateLabel(x.start)} to ${dateLabel(x.end)}` : "");
  return m.before_window ? `Before ${w(m.before_window)} · after ${w(m.window)}` : w(m.window);
}

export function sourceLabel(source?: string | null): string {
  const kind = (source ?? "").split(":")[0];
  return kind === "work_orders" ? "CMMS work orders" : kind === "pilot_result" ? "Result confirmed by the plant"
    : kind === "project" ? "Project result from MES counts" : "Source record";
}

export function statusBadge(s: CaseStudyStatus): { tone: "neutral" | "info" | "success" | "accent"; label: string } {
  switch (s) {
    case "draft": return { tone: "neutral", label: "Draft" };
    case "sent_for_approval": return { tone: "info", label: "Waiting for the plant" };
    case "approved": return { tone: "accent", label: "Approved, not published" };
    case "published": return { tone: "success", label: "Published" };
    default: return { tone: "neutral", label: "Withdrawn" };
  }
}

export function approvalLink(origin: string, path: string): string {
  return `${origin.replace(/\/$/, "")}${path}`;
}
