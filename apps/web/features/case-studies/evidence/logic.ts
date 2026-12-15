/**
 * Evidence-built case studies (brief 215). Pure and unit-tested; no LLM, no network. A study is built from a verified fix
 * (185) or a project (201) and the shift records around it: which shifts are compared, when we refuse, the maths, the
 * words, and the approval of the exact words and numbers. The plant's approval is bound to a fingerprint of everything
 * that is shown, so any edit after approval blocks export until the plant approves again.
 */
import { allowedNumbers, dateLabel, numbersIn, unbackedNumbers } from "../logic";
import type { CaseStudyMetric } from "../types";
import type {
  EvidenceApproval, EvidenceResult, EvidenceSource, EvidenceStudy, Selection, ShiftRecord, WindowShifts, WindowStats,
} from "./types";

export const MIN_TRUSTED_SHIFTS = 5;
export const MAX_SHIFTS_PER_WINDOW = 42;
export const DEFAULT_LABEL = "A manufacturing plant";
export const YEAR_DAYS = 365;

const DAY = 86_400_000;
const t = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
const spanDays = (a: string, b: string) => Math.round((t(b) - t(a)) / DAY) + 1;
const r1 = (n: number) => Math.round(n * 10) / 10;
const num = (n: number) => String(r1(n));
const isTrusted = (s: ShiftRecord) => s.trust === "trusted";

function window(shifts: ShiftRecord[], all: ShiftRecord[]): WindowShifts {
  const dates = shifts.map((s) => s.date).sort();
  const start = dates[0] ?? "";
  const end = dates[dates.length - 1] ?? "";
  return { shifts, start, end, span_days: shifts.length ? spanDays(start, end) : 0, excluded: all.filter((s) => !isTrusted(s)).length };
}

const pick = <T,>(counts: Map<T, number>): T | null => {
  let best: T | null = null;
  for (const [k, n] of counts) if (best === null || n > counts.get(best)! || (n === counts.get(best) && String(k) < String(best))) best = k;
  return best;
};

/** Which shifts are compared. Same shift pattern, same product where possible, trusted shifts only, the same number each
 *  side, the ones nearest the fix. Refuses (with the reason) under MIN_TRUSTED_SHIFTS trusted shifts on either side. */
export function selectWindows(src: EvidenceSource): Selection {
  const before0 = src.shifts.filter((s) => s.date < src.done_at);
  const after0 = src.shifts.filter((s) => s.date >= src.done_at);
  const patterns = [...new Set(src.shifts.map((s) => s.pattern))].sort();
  let pattern = patterns[0] ?? "";
  let bestScore: [number, number] = [-1, -1];
  for (const p of patterns) {
    const tb = before0.filter((s) => s.pattern === p && isTrusted(s)).length;
    const ta = after0.filter((s) => s.pattern === p && isTrusted(s)).length;
    const score: [number, number] = [Math.min(tb, ta), tb + ta];
    if (score[0] > bestScore[0] || (score[0] === bestScore[0] && score[1] > bestScore[1])) { bestScore = score; pattern = p; }
  }
  const bIn = before0.filter((s) => s.pattern === pattern);
  const aIn = after0.filter((s) => s.pattern === pattern);

  // Same product where possible: the product most run (trusted) after the fix, if both sides have enough of it.
  const prod = new Map<string, number>();
  for (const s of aIn) if (isTrusted(s) && s.product) prod.set(s.product, (prod.get(s.product) ?? 0) + 1);
  const dominant = pick(prod);
  let b = bIn;
  let a = aIn;
  let product: string | null = null;
  let matched = true;
  if (dominant) {
    const bp = bIn.filter((s) => s.product === dominant);
    const ap = aIn.filter((s) => s.product === dominant);
    if (bp.filter(isTrusted).length >= MIN_TRUSTED_SHIFTS && ap.filter(isTrusted).length >= MIN_TRUSTED_SHIFTS) { b = bp; a = ap; product = dominant; }
    else matched = false;
  }
  const tb = b.filter(isTrusted).sort((x, y) => x.date.localeCompare(y.date) || x.id.localeCompare(y.id));
  const ta = a.filter(isTrusted).sort((x, y) => x.date.localeCompare(y.date) || x.id.localeCompare(y.id));

  const refusals: string[] = [];
  for (const [name, trusted, all] of [["Before", tb, b], ["After", ta, a]] as const) {
    if (trusted.length >= MIN_TRUSTED_SHIFTS) continue;
    const bad = all.length - trusted.length;
    refusals.push(`${name} window has ${trusted.length} of the ${MIN_TRUSTED_SHIFTS} trusted shifts needed.` +
      (bad > 0 ? ` ${bad} ${bad === 1 ? "shift" : "shifts"} in the ${name.toLowerCase()} window had data that was not trusted and ${bad === 1 ? "is" : "are"} left out.` : ""));
  }
  if (refusals.length) return { ok: false, refusals };

  const n = Math.min(tb.length, ta.length, MAX_SHIFTS_PER_WINDOW);
  return {
    ok: true, pattern, product, product_matched: matched,
    before: window(tb.slice(tb.length - n), b), after: window(ta.slice(0, n), a),
  };
}

const mean = (xs: number[]) => (xs.length ? xs.reduce((s, x) => s + x, 0) / xs.length : null);

function stats(w: WindowShifts): WindowStats & { start: string; end: string } {
  const oee = w.shifts.every((s) => s.oee_pct != null) ? mean(w.shifts.map((s) => s.oee_pct!)) : null;
  const cov = mean(w.shifts.filter((s) => s.reason_coverage_pct != null).map((s) => s.reason_coverage_pct!));
  return {
    shifts: w.shifts.length, minutes: r1(w.shifts.reduce((s, x) => s + x.downtime_minutes, 0)), stops: w.shifts.reduce((s, x) => s + x.stops, 0),
    oee: oee == null ? null : r1(oee), coverage: cov == null ? null : r1(cov), trusted: w.shifts.length, excluded: w.excluded, start: w.start, end: w.end,
  };
}

export function buildResult(src: EvidenceSource, sel: Extract<Selection, { ok: true }>): EvidenceResult {
  const before = stats(sel.before);
  const after = stats(sel.after);
  const recovered = r1(before.minutes - after.minutes);
  const source = `${src.kind}:${src.id}`;
  const win = { start: after.start, end: after.end };
  const bwin = { start: before.start, end: before.end };
  const metrics: CaseStudyMetric[] = [
    { key: "minutes_lost", label: `Downtime minutes (${before.shifts} shifts each side)`, value: r1(after.minutes - before.minutes), unit: "minutes",
      before: before.minutes, after: after.minutes, window: win, before_window: bwin, source, note: "Summed from the line's stop log, trusted shifts only." },
    { key: "stops", label: "Stops", value: after.stops - before.stops, unit: "stops", before: before.stops, after: after.stops, window: win, before_window: bwin, source },
  ];
  if (before.oee != null && after.oee != null) {
    metrics.push({ key: "oee_change", label: "OEE (average per shift)", value: r1(after.oee - before.oee), unit: "points", before: before.oee, after: after.oee,
      window: win, before_window: bwin, source, note: "Mean OEE over the same shifts." });
  }
  if (src.cost_per_minute != null && recovered > 0) {
    metrics.push({ key: "cost_recovered", label: "Cost of the minutes recovered", value: r1(recovered * src.cost_per_minute), unit: "USD", window: win, source,
      note: `At ${num(src.cost_per_minute)} USD per minute, the cost the plant set.` });
  }
  return {
    pattern: sel.pattern, product: sel.product, product_matched: sel.product_matched, before, after,
    span_days: Math.min(sel.before.span_days, sel.after.span_days), recovered_minutes: recovered, cost_per_minute: src.cost_per_minute, metrics,
  };
}

/* ---------- Words, without extrapolation ---------- */

/** "over 6 weeks" when at least two weeks were measured, else days. Never a longer period than was measured. */
export function periodPhrase(days: number): string {
  if (days < 14) return `over ${days} ${days === 1 ? "day" : "days"}`;
  return `over ${Math.floor(days / 7)} weeks`;
}

/** A per-year figure needs 12 months measured on each side. */
export const annualisedAllowed = (days: number) => days >= YEAR_DAYS;

const YEARLY = /\b(?:per|a|each|every)\s+year\b|\bannual(?:ly|ised|ized)?\b|\byearly\b|\/\s*year\b|\bper\s+annum\b/i;
const MONTHLY = /\b(?:per|a|each|every)\s+month\b|\bmonthly\b|\/\s*month\b/i;

export function textProblems(text: string, spanDaysMeasured: number): string[] {
  const out: string[] = [];
  if (!annualisedAllowed(spanDaysMeasured) && YEARLY.test(text)) out.push(`The words give a per-year figure but only ${spanDaysMeasured} ${spanDaysMeasured === 1 ? "day was" : "days were"} measured (12 months are needed).`);
  if (spanDaysMeasured < 28 && MONTHLY.test(text)) out.push(`The words give a per-month figure but only ${spanDaysMeasured} ${spanDaysMeasured === 1 ? "day was" : "days were"} measured.`);
  return out;
}

export function draftText(r: EvidenceResult): { title: string; summary: string } {
  const period = periodPhrase(r.span_days);
  const verb = r.recovered_minutes > 0 ? "fell" : r.recovered_minutes < 0 ? "rose" : "stayed";
  const move = verb === "stayed" ? `stayed at ${num(r.after.minutes)} minutes` : `${verb} from ${num(r.before.minutes)} to ${num(r.after.minutes)} minutes`;
  const parts = [`Comparing ${r.before.shifts} trusted shifts before the fix with ${r.after.shifts} after it, on the same shift pattern${r.product ? " and the same product" : ""}, downtime ${move} ${period}.`];
  if (r.before.oee != null && r.after.oee != null) parts.push(`Average OEE per shift went from ${num(r.before.oee)} to ${num(r.after.oee)}.`);
  const cost = r.metrics.find((m) => m.key === "cost_recovered");
  if (cost && r.cost_per_minute != null) parts.push(`At the plant's own cost of ${num(r.cost_per_minute)} USD per minute, the minutes recovered are worth ${num(cost.value)} USD.`);
  return { title: `Downtime ${verb === "stayed" ? "unchanged" : move} ${period}`, summary: parts.join(" ") };
}

/** Numbers the words may use: every shown metric's numbers plus the counts that describe the comparison. */
export function wordNumbers(study: Pick<EvidenceStudy, "result" | "tickets" | "line_book_changes">): Set<string> {
  const r = study.result;
  const ok = allowedNumbers(r.metrics);
  const add = (n: number | null) => { if (n != null && Number.isFinite(n)) ok.add(String(r1(Math.abs(n)))); };
  for (const n of [r.before.shifts, r.after.shifts, r.span_days, Math.floor(r.span_days / 7), r.recovered_minutes, r.cost_per_minute, r.before.oee, r.after.oee,
    study.tickets, study.line_book_changes]) add(n);
  return ok;
}

export function unbackedWords(text: string, study: Pick<EvidenceStudy, "result" | "tickets" | "line_book_changes">): string[] {
  const ok = wordNumbers(study);
  const strict = unbackedNumbers(text, study.result.metrics);
  return strict.filter((n) => !ok.has(n.replace(/,/g, "")));
}

const leaks = (text: string, names: string[]) => names.map((n) => n.trim()).filter((n) => n.length >= 3
  && new RegExp(`(?<!\\w)${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?!\\w)`, "i").test(text));

/* ---------- The study and its approval ---------- */

export function makeStudy(src: EvidenceSource, result: EvidenceResult, o: { id: string; now: string; approverName: string }): EvidenceStudy {
  const text = draftText(result);
  return {
    id: o.id, source_kind: src.kind, source_id: src.id, source_title: src.title, status: "draft", ...text, anonymised: true, anon_label: DEFAULT_LABEL,
    plant_name: src.plant_name, hidden_names: [src.line_name, src.machine_name ?? ""].filter(Boolean), approver_name: o.approverName, logo: null, result,
    tickets: src.tickets.length, line_book_changes: src.line_book_changes.length, approval: null, created_at: o.now,
  };
}

export const shownName = (s: Pick<EvidenceStudy, "anonymised" | "anon_label" | "plant_name">) => (s.anonymised ? s.anon_label : s.plant_name);

/** Why a draft cannot go to the plant yet. Empty = it can. */
export function sendBlockers(s: EvidenceStudy): string[] {
  const out: string[] = [];
  const r = s.result;
  if (r.before.trusted < MIN_TRUSTED_SHIFTS || r.after.trusted < MIN_TRUSTED_SHIFTS) out.push(`Both windows need at least ${MIN_TRUSTED_SHIFTS} trusted shifts.`);
  if (!s.title.trim()) out.push("Give the study a title.");
  for (const [field, text] of [["title", s.title], ["summary", s.summary]] as const) {
    const bad = unbackedWords(text, s);
    if (bad.length) out.push(`The number ${bad[0]} in the ${field} is not a measured result.`);
  }
  out.push(...textProblems(`${s.title}. ${s.summary}`, r.span_days));
  if (s.anonymised) {
    if (s.anon_label.trim().length < 3) out.push("Add the label the plant is shown as, e.g. \"A packaging plant in the Southeast\".");
    const names = [s.plant_name, ...s.hidden_names];
    for (const [field, text] of [["title", s.title], ["summary", s.summary], ["label", s.anon_label]] as const) {
      const hit = leaks(text, names)[0];
      if (hit) out.push(`The ${field} names the plant or its equipment (${hit}); an anonymised study must not.`);
    }
  } else if (!s.plant_name.trim()) out.push("Add the plant name to show.");
  if (!s.approver_name.trim()) out.push("Name the approver: the person at the plant who approves it.");
  return out;
}

const normName = (n: string) => n.trim().replace(/\s+/g, " ").toLowerCase();

function cyrb53(str: string): string {
  let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
  for (let i = 0; i < str.length; i++) {
    const ch = str.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(16);
}

/** Everything the plant approves: the words, how the plant is named, the logo, and every number shown. */
export function fingerprint(s: EvidenceStudy): string {
  const r = s.result;
  return cyrb53(JSON.stringify({
    t: s.title, s: s.summary, a: s.anonymised, who: shownName(s), logo: s.logo ? [s.logo.name, s.logo.data_url] : null,
    m: r.metrics.map((m) => [m.key, m.unit, m.value, m.before ?? null, m.after ?? null, m.window ?? null, m.before_window ?? null]),
    rec: r.recovered_minutes, span: r.span_days, n: [r.before.shifts, r.after.shifts], tk: s.tickets, lb: s.line_book_changes,
  }));
}

export function approve(s: EvidenceStudy, f: { name: string; role: string; plantName: boolean; logo: boolean }, now: string): EvidenceStudy {
  if (s.status !== "awaiting_approval") throw new Error("This study is not waiting for approval.");
  if (normName(f.name) !== normName(s.approver_name)) throw new Error(`Only ${s.approver_name}, the named approver, can approve this study.`);
  if (!f.role.trim()) throw new Error("Enter your role at the plant.");
  if (!s.anonymised && !f.plantName) throw new Error("This study shows the plant's name: tick the box to approve that, or ask for changes.");
  const approval: EvidenceApproval = {
    approver_name: s.approver_name, approver_role: f.role.trim(), approved_at: now, fingerprint: fingerprint(s),
    plant_name_approved: !s.anonymised && f.plantName, logo_approved: !!s.logo && f.logo,
  };
  return { ...s, status: "approved", approval };
}

/** Why the study cannot be exported yet; null when it can. */
export function exportBlocker(s: EvidenceStudy): string | null {
  if (s.status !== "approved" || !s.approval) return "Not approved yet: the plant's named approver must approve the exact text and numbers before it can be exported.";
  if (s.approval.fingerprint !== fingerprint(s)) return "The text or numbers changed after approval, so the plant must approve it again.";
  return null;
}

export const approvedLine = (s: EvidenceStudy) => (s.approval ? `Approved by ${s.approval.approver_role} on ${dateLabel(s.approval.approved_at.slice(0, 10))}` : "");
export const logoShown = (s: EvidenceStudy) => (s.logo && s.approval?.logo_approved ? s.logo : null);
export const refusalTitle = "Not enough trusted data to build a case study";
export { numbersIn };
