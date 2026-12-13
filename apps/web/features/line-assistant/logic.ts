/** Pure helpers for the line Ask page. No React, no fetch: unit-tested in logic.test.ts. */
import type { Role } from "../roles/logic";
import type { AiStatus, CitationKind, Evidence, HistoryEntry, LineAnswer, LineCitation, Rating, RefusalKind, Suggestion } from "./types";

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
    case "not_configured":
      return "AI is off for this company. Still working: the line's top losses from the KPI rules, every source link, and the Troubleshoot, KPI and work order pages. Ask your admin to turn AI on for written answers.";
    case "failed": return "The AI service did not answer. Showing the line's top losses from the KPI rules.";
    case "unparsed": return "The AI answer could not be read. Try asking again or rephrase the question.";
    default: return null;
  }
}

export function droppedNote(n: number): string | null {
  if (!n) return null;
  return `${n} line${n === 1 ? "" : "s"} removed by the fixed rules (uncited, unsafe or a number no source holds).`;
}

/** A reply that is slow enough to say so (and offer Cancel). */
export const SLOW_MS = 6000;

// ---- suggested questions per role (brief 186) ------------------------------------------------

/** Questions worth asking first for this role. The server's own picks (from the data on file) follow them. */
export function roleQuestions(role: Role | null, lineName: string): string[] {
  switch (role) {
    case "manager": return [`Why did ${lineName} lose more time this week?`, "Which open proposal pays back fastest?"];
    case "maintenance": return ["What usually fixes F-231 on the filler?", "Which parts on the line are end of life or discontinued?"];
    case "line-owner": return ["What should we fix first?", "Why was OEE down on Wednesday?"];
    default: return [];
  }
}

export function mergeSuggestions(role: Role | null, lineName: string, server: Suggestion[], max = 8): Suggestion[] {
  const seen = new Set<string>();
  const out: Suggestion[] = [];
  const add = (s: Suggestion) => { const k = s.question.trim().toLowerCase(); if (!seen.has(k)) { seen.add(k); out.push(s); } };
  const fromServer = new Map(server.map((s) => [s.question.trim().toLowerCase(), s]));
  for (const q of roleQuestions(role, lineName)) add(fromServer.get(q.trim().toLowerCase()) ?? { question: q, why: "Suggested for your role" });
  server.forEach(add);
  return out.slice(0, max);
}

// ---- honest states ---------------------------------------------------------------------------

export type AnswerState = "cited" | "refused" | "no_data" | "no_source";

/** What the page should say about an answer: it has sources, it was refused, the data is not on file, or nothing backs it. */
export function answerState(a: LineAnswer): AnswerState {
  if (a.refused) return "refused";
  if (a.citations.length > 0 && a.evidence.length > 0) return "cited";
  return a.missing.length > 0 ? "no_data" : "no_source";
}

/** Who to take an unsourced question to, by role. Plain words, never a verdict. */
export function whoToAsk(role: Role | null): string {
  switch (role) {
    case "manager": return "Ask the line owner, who knows this line's data, or the maintenance lead for repair history.";
    case "maintenance": return "Ask the line owner, or the controls engineer who last changed this machine.";
    case "line-owner": return "Ask the maintenance lead for repair history, or the controls engineer for the machine's logic.";
    default: return "Ask the line owner or the maintenance lead: they know what is not written down yet.";
  }
}

// ---- feedback --------------------------------------------------------------------------------

export const FEEDBACK_NOTE_MAX = 500;
export const RATINGS: { key: Rating; label: string }[] = [
  { key: "right", label: "Right" }, { key: "partly", label: "Partly" }, { key: "wrong", label: "Wrong" },
];

export function feedbackProblem(rating: Rating | null, note: string): string | null {
  if (!rating) return "Pick Right, Partly or Wrong.";
  if (note.length > FEEDBACK_NOTE_MAX) return `Keep the note under ${FEEDBACK_NOTE_MAX} characters.`;
  return null;
}

// ---- history: the last 20 questions of a line ---------------------------------------------------

export const HISTORY_MAX = 20;
export const historyKey = (lineId: string) => `rl.ask.history.v1.${lineId}`;
const qkey = (q: string) => q.trim().replace(/\s+/g, " ").toLowerCase();

/** Newest first, one entry per question (asking again replaces the old entry), at most 20. */
export function pushHistory(list: HistoryEntry[], entry: HistoryEntry): HistoryEntry[] {
  return [entry, ...list.filter((h) => qkey(h.question) !== qkey(entry.question))].slice(0, HISTORY_MAX);
}

/** Stored history, or [] when it is missing or damaged. Entries that do not look like an answer are dropped. */
export function parseHistory(raw: string | null | undefined): HistoryEntry[] {
  if (!raw) return [];
  try {
    const v: unknown = JSON.parse(raw);
    if (!Array.isArray(v)) return [];
    return v.filter((h): h is HistoryEntry =>
      !!h && typeof h.id === "string" && typeof h.question === "string" && typeof h.at === "string" &&
      !!h.answer && Array.isArray(h.answer.evidence) && Array.isArray(h.answer.citations) && Array.isArray(h.answer.missing) &&
      Array.isArray(h.answer.actions) && Array.isArray(h.answer.dropped)).slice(0, HISTORY_MAX);
  } catch { return []; }
}
