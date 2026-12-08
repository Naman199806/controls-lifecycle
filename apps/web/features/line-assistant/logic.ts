/** Pure helpers for the line Ask page. No React, no fetch: unit-tested in logic.test.ts. */
import type { AiStatus, CitationKind, Evidence, LineAnswer, LineCitation, RefusalKind } from "./types";

export const MAX_QUESTION = 1000;

/** Why the question cannot be sent yet, or null. The server checks again. */
export function askProblem(question: string): string | null {
  const q = question.trim();
  if (!q) return "Type a question about this line, or pick one below.";
  if (q.length > MAX_QUESTION) return `Keep the question under ${MAX_QUESTION} characters.`;
  return null;
}

/** Citation number (1-based, in order of first use in the evidence) for each cited source. */
export function citationNumbers(a: LineAnswer): Map<string, number> {
  const out = new Map<string, number>();
  const known = new Set(a.citations.map((c) => c.id));
  const add = (id: string) => { if (known.has(id) && !out.has(id)) out.set(id, out.size + 1); };
  for (const e of a.evidence) { e.numbers.forEach((n) => add(n.source)); e.sources.forEach(add); }
  for (const c of a.citations) add(c.id);
  return out;
}

export function orderedCitations(a: LineAnswer): LineCitation[] {
  const n = citationNumbers(a);
  return [...a.citations].sort((x, y) => (n.get(x.id) ?? 999) - (n.get(y.id) ?? 999));
}

export type Segment = { text: string } | { text: string; source: string };

/** Split an evidence line into plain text and numbers, each number tied to the source that holds it.
 *  Numbers are matched left to right in the order the server listed them. */
export function segments(e: Evidence): Segment[] {
  const out: Segment[] = [];
  let at = 0;
  for (const n of e.numbers) {
    const i = findNumber(e.text, n.text, at);
    if (i < 0) continue;
    if (i > at) out.push({ text: e.text.slice(at, i) });
    out.push({ text: n.text, source: n.source });
    at = i + n.text.length;
  }
  if (at < e.text.length) out.push({ text: e.text.slice(at) });
  return out;
}

/** Index of `num` in `text` from `from`, not inside a longer number ("5" is not found in "45"). */
function findNumber(text: string, num: string, from: number): number {
  let i = text.indexOf(num, from);
  while (i >= 0) {
    const before = text[i - 1] ?? "", after = text[i + num.length] ?? "";
    if (!/[\d.]/.test(before) && !/\d/.test(after) && !(after === "." && /\d/.test(text[i + num.length + 1] ?? ""))) return i;
    i = text.indexOf(num, i + 1);
  }
  return -1;
}

export const KIND_LABEL: Record<CitationKind, string> = {
  kpi: "KPIs", loss: "Loss", event: "Stop", events: "Stops", flag: "SPC flag", param: "Process", work_order: "Work order",
  part: "Part", risk: "Risk score", proposal: "Proposal", alarm: "Robot alarm", machine: "Machine",
  fault_code: "Fault table", manual: "Manual", plc: "PLC logic",
};

/** Only links inside the app are followed (sources come from the server, but never trust a URL blindly). */
export function safeHref(href: string | null | undefined): string | null {
  return href && href.startsWith("/") && !href.startsWith("//") ? href : null;
}

export const REFUSAL_TITLE: Record<RefusalKind, string> = {
  safety: "Safety devices are not bypassed",
  read_only: "Read-only toward the plant",
  compatibility: "Compatibility is a rule verdict",
  out_of_scope: "Outside this line's data",
};

export function aiNote(status: AiStatus): string | null {
  switch (status) {
    case "not_configured": return "AI is not set up for this site. Showing the line's top losses from the KPI rules.";
    case "failed": return "The AI service did not answer. Showing the line's top losses from the KPI rules.";
    case "unparsed": return "The AI answer could not be read. Try asking again or rephrase the question.";
    default: return null;
  }
}

export function droppedNote(n: number): string | null {
  if (!n) return null;
  return `${n} line${n === 1 ? "" : "s"} removed by the fixed rules (uncited, unsafe or a number no source holds).`;
}
