/** Pure helpers for the Troubleshoot tab. No React, no fetch: unit-tested in logic.test.ts. */
import type { AnswerItem, Citation, FaultCode, FaultJobResult, Found, Likelihood, SafetyKey, TroubleshootAnswer } from "./types";

export const MAX_CODE = 40;
export const MAX_QUESTION = 1000;
export const MAX_MANUAL_BYTES = 25 * 1024 * 1024;

/** Why the form cannot be sent yet, or null. The server checks again. */
export function askProblem(code: string, question: string): string | null {
  if (!code.trim() && !question.trim()) return "Enter the fault code on the screen, or describe the problem.";
  if (code.trim().length > MAX_CODE) return `Fault codes are at most ${MAX_CODE} characters.`;
  if (question.trim().length > MAX_QUESTION) return `Keep the question under ${MAX_QUESTION} characters.`;
  return null;
}

export function fileProblem(f: { name: string; size: number }): string | null {
  if (!/\.pdf$/i.test(f.name)) return "Manuals must be PDF files.";
  if (f.size === 0) return "This file is empty.";
  if (f.size > MAX_MANUAL_BYTES) return "This PDF is larger than 25 MB. Upload the alarm chapter on its own.";
  return null;
}

/** The code to prefill from the URL: `?code=` (search, parts, fault trace) or `?fault=` (alerts, floor). */
export function prefillCode(q: { code: string | null; fault: string | null }): string {
  const raw = q.code?.trim() ? q.code : (q.fault ?? "");
  return raw.trim().slice(0, MAX_CODE);
}

/** Same key the parser uses: 'E-101' == 'e 101'; 'AL.016' == 'AL16'. */
export function normalizeCode(raw: string): string {
  return raw.toUpperCase().replace(/[^A-Z0-9]/g, "").replace(/(?<!\d)0+(?=\d)/g, "");
}

export const LIKELIHOOD_LABEL: Record<Likelihood, string> = { high: "Most likely", medium: "Possible", low: "Less likely" };

export function likelihoodOf(i: AnswerItem): Likelihood {
  return i.likelihood === "high" || i.likelihood === "low" ? i.likelihood : "medium";
}

/** Order the safety block: lockout/tagout first, then hazards, then guards and read-only. */
const SAFETY_ORDER: SafetyKey[] = ["loto", "high_voltage", "stored_energy", "guards", "read_only"];
export function orderedSafety<T extends { key: SafetyKey }>(lines: T[]): T[] {
  return [...lines].sort((a, b) => SAFETY_ORDER.indexOf(a.key) - SAFETY_ORDER.indexOf(b.key));
}

export const SAFETY_TITLE: Record<SafetyKey, string> = {
  loto: "Lockout/tagout first",
  high_voltage: "High voltage",
  stored_energy: "Stored energy",
  guards: "Guards and interlocks",
  read_only: "Read-only",
};

/** Citation number (1-based, in order of first use in the answer) for each cited source. */
export function citationNumbers(a: TroubleshootAnswer): Map<string, number> {
  const out = new Map<string, number>();
  const known = new Set(a.citations.map((c) => c.id));
  const add = (id: string) => { if (known.has(id) && !out.has(id)) out.set(id, out.size + 1); };
  for (const i of [...a.causes, ...a.checks, ...a.fix_steps]) i.sources.forEach(add);
  for (const p of a.parts) add(p.source);
  for (const w of a.last_time) add(w.source);
  for (const c of a.citations) add(c.id);
  return out;
}

export function orderedCitations(a: TroubleshootAnswer): Citation[] {
  const n = citationNumbers(a);
  return [...a.citations].sort((x, y) => (n.get(x.id) ?? 999) - (n.get(y.id) ?? 999));
}

/** What the search found that the answer does not already show as a source. */
export function extraFound(a: TroubleshootAnswer): Found[] {
  const cited = new Set(a.citations.map((c) => c.id));
  return (a.found ?? []).filter((f) => !cited.has(f.source_id));
}

/** Everything the fixed rules check against the files: the sources, and the words found (a page quote is compared). */
export function checkedCitations(a: TroubleshootAnswer): (Citation | Found)[] {
  return [...a.citations, ...extraFound(a)];
}

export function shelfLabel(qty: number | null): string {
  if (qty == null) return "No storeroom checked";
  if (qty === 0) return "None on the shelf";
  return `${qty} on the shelf`;
}

export function fmtDowntime(min: number | null): string | null {
  if (min == null) return null;
  if (min < 60) return `${min} min down`;
  const h = Math.floor(min / 60), m = min % 60;
  return m ? `${h} h ${m} min down` : `${h} h down`;
}

export function aiNote(a: TroubleshootAnswer): string | null {
  switch (a.ai_status) {
    case "not_configured": return "AI is not set up for this site. Showing what your documents, fault table, parts and work orders say.";
    case "failed": return "The AI did not answer this time. Showing what your documents, fault table, parts and work orders say.";
    case "unparsed": return "The AI answer could not be read. Showing what your documents, fault table, parts and work orders say.";
    default: return null;
  }
}

/** Library codes matching what the technician typed so far (for quick picks). */
export function matchCodes(lib: FaultCode[], typed: string, limit = 6): FaultCode[] {
  const key = normalizeCode(typed);
  if (!key) return [];
  return lib.filter((f) => normalizeCode(f.code).startsWith(key)).slice(0, limit);
}

export function jobSummary(r: FaultJobResult): string[] {
  const out = [`Read ${r.pages_read} page${r.pages_read === 1 ? "" : "s"}, ${r.tables} alarm table${r.tables === 1 ? "" : "s"}.`];
  out.push(`${r.rule_rows} code${r.rule_rows === 1 ? "" : "s"} from tables, ${r.ai_rows} AI suggestion${r.ai_rows === 1 ? "" : "s"} waiting in Review.`);
  if (r.duplicates) out.push(`${r.duplicates} already read before.`);
  if (r.ai_status === "not_configured") out.push("AI is not set up: only the tables were read.");
  if (r.ai_status === "ai_off") out.push("AI is off: only the tables were read.");
  return out;
}

/** Brief 266: "Create work order" on a troubleshoot answer. The ticket form opens with the machine and the fault code
 *  already on it, so the fix written when it closes is found the next time that fault comes back. */
export function workOrderHref(machineId: string, code?: string): string {
  const q = new URLSearchParams({ kind: "work_order", machine: machineId });
  if (code) { q.set("from", "fault"); q.set("fault", code); }
  q.set("back", `/machines/${machineId}/troubleshoot${code ? `?code=${code}` : ""}`);
  return `/tickets/new?${q.toString()}`;
}
