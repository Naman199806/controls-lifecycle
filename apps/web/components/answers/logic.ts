/** Pure helpers for CitedAnswer (brief 120). The checks themselves are fixed rules on the server
 *  (rules.answer_checks); nothing here decides whether a citation checks out. */
import type { AnswerCheck, CheckResult, CheckStatus, RawCitation, Verdict } from "./types";

export const MAX_WHAT_WRONG = 2000;
export const MAX_ANSWER_TEXT = 20000;
export const CHECKING = "Checking each citation against your files…";
export const CHECK_FAILED = "Could not verify: the citation check did not run. Treat this answer as unchecked.";

export const STATUS_LABEL: Record<CheckStatus, string> = {
  verified: "Checked",
  not_verified: "Could not verify",
  not_checked: "Not checked",
};

export const STATUS_TONE: Record<CheckStatus, "success" | "danger" | "neutral"> = {
  verified: "success",
  not_verified: "danger",
  not_checked: "neutral",
};

export const VERDICT_LABEL: Record<Verdict, string> = { right: "Right", wrong: "Wrong", partly: "Partly right" };

export const OPEN_LABEL: Record<string, string> = {
  rung: "Open rung", manual: "Open page", part: "Open part", work_order: "Open work order",
};

const enc = encodeURIComponent;

/** One tap to the source: the rung in the fault trace, the manual page, the part with its bins, the work order. */
export function openHref(r: CheckResult, machineId: string | null): string | null {
  const o = r.open;
  const m = machineId ? `/machines/${enc(machineId)}` : null;
  if (o.kind === "rung" && m && o.program && o.routine) {
    const q = new URLSearchParams({ routine: `${o.program}/${o.routine}` });
    if (o.number != null) q.set("rung", String(o.number));
    return `${m}/fault-trace?${q.toString()}`;
  }
  if (o.kind === "manual" && m && o.document_id) {
    const q = new URLSearchParams({ document: o.document_id });
    if (o.page != null) q.set("page", String(o.page));
    return `${m}/manuals?${q.toString()}`;
  }
  if (o.kind === "part" && o.catalog_number) return `/spares?catalog=${enc(o.catalog_number)}`;
  if (o.kind === "work_order" && m && o.work_order) return `${m}/work-orders?wo=${enc(o.work_order)}`;
  return null;
}

/** Banner tone for the whole answer: every citation checked, or at least one could not be verified. */
export function summaryTone(a: Pick<AnswerCheck, "all_verified" | "results">): "success" | "danger" | "neutral" {
  if (a.all_verified) return "success";
  return a.results.some((r) => r.status === "not_verified") || a.results.length === 0 ? "danger" : "neutral";
}

/** Failed checks first, so "could not verify" is never below the fold. */
export function orderedResults(results: CheckResult[]): CheckResult[] {
  const rank: Record<CheckStatus, number> = { not_verified: 0, verified: 1, not_checked: 2 };
  return results.map((r, i) => ({ r, i })).sort((x, y) => rank[x.r.status] - rank[y.r.status] || x.i - y.i).map((x) => x.r);
}

export function feedbackProblem(verdict: Verdict | null, whatWrong: string): string | null {
  if (!verdict) return "Pick right, wrong or partly right.";
  if (whatWrong.trim().length > MAX_WHAT_WRONG) return `Keep it under ${MAX_WHAT_WRONG} characters.`;
  return null;
}

/** Right is sent at once; wrong and partly ask "what was wrong" first (optional, but it files a correction). */
export function asksWhatWrong(v: Verdict): boolean {
  return v !== "right";
}

export function thanksLine(v: Verdict, correctionId: string | null): string {
  if (v === "right") return "Thanks. Marked right; it counts toward this line's accuracy.";
  const base = `Thanks. Marked ${v === "wrong" ? "wrong" : "partly right"}.`;
  return correctionId ? `${base} Filed as a correction for review on the machine's knowledge page.` : base;
}

/** The answer's text as one string, for the check request (the server fingerprints it). */
export function answerText(parts: (string | null | undefined)[]): string {
  return parts.map((p) => (p ?? "").trim()).filter(Boolean).join("\n").slice(0, MAX_ANSWER_TEXT);
}

/** Drop empty fields so the request stays small; keep at most 200 citations (the server's limit). */
export function cleanCitations(cites: RawCitation[]): RawCitation[] {
  return cites.slice(0, 200).map((c) => Object.fromEntries(Object.entries(c).filter(([, v]) => v != null && v !== "")) as RawCitation);
}

export function wrongBeforeLine(a: Pick<AnswerCheck, "wrong_before">): string | null {
  if (!a.wrong_before) return null;
  const why = a.wrong_before.what_wrong ? `: "${a.wrong_before.what_wrong}"` : ".";
  return `An earlier copy of this answer was marked wrong${why} It is hidden until you choose to see it.`;
}
