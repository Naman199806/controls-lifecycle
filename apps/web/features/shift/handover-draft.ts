/** The handover draft (brief 259): the shift's own data turned into short lines by fixed rules, each with a link to
 *  its source. The engineer then ticks, strikes, adds notes and pins "watch this"; the result is plain text that is
 *  saved as the lead notes of the shift report and signed. Pure and unit-tested. No AI decides anything here: a
 *  rephrase, if one is ever added, lives in packages/ai and may only reword a line, never add or drop one. */
import type { Fact, ShiftReport } from "./types";

export type LineKind = "stop" | "ticket" | "work_order" | "pm_missed" | "pm_done" | "round" | "changeover" | "alert" | "part" | "process" | "action";

export interface DraftLine { id: string; kind: LineKind; text: string; href: string | null; source: string }

/** Rows other features already hold for this line, reduced to what the rules need. */
export interface SourceRow { id: string; text: string; href: string | null; at?: string | null }
export interface PmRow { id: string; title: string; machine: string | null; intervalDays: number | null; lastDoneAt: string | null; href: string | null }
export interface ShiftSources {
  workOrders: SourceRow[];   // open work orders (closed_at empty), opened before the shift ended
  pms: PmRow[];              // approved PM tasks of the line's machines
  rounds: SourceRow[];       // round findings answered during the shift
  changeovers: SourceRow[];  // changeovers started during the shift
  alerts: SourceRow[];       // alerts still unread/open at shift end
  failed: string[];          // names of sources that could not be loaded; the draft says so instead of hiding it
}
export const NO_SOURCES: ShiftSources = { workOrders: [], pms: [], rounds: [], changeovers: [], alerts: [], failed: [] };

export const MAX_TOP_STOPS = 3;
export const MAX_PER_KIND = 5;
const DAY = 86_400_000;

export const KIND_TITLE: Record<LineKind, string> = {
  stop: "Top stops", ticket: "Open tickets", work_order: "Open work orders", pm_missed: "PMs missed", pm_done: "PMs done",
  round: "Round findings", changeover: "Changeovers", alert: "Alerts still open", part: "Parts used", process: "Process flags", action: "Open actions",
};
export const KIND_ORDER: LineKind[] = ["stop", "ticket", "work_order", "pm_missed", "pm_done", "round", "changeover", "alert", "process", "part", "action"];

/** Where each kind of line comes from; shown beside the line so nobody has to trust it blindly. */
const SOURCE: Record<LineKind, string> = {
  stop: "Stop log: top losses of the shift by minutes", ticket: "Incidents opened or still open this shift",
  work_order: "Work orders imported from the CMMS, not closed", pm_missed: "PM task interval ran out before shift end, not done in the shift",
  pm_done: "PM task completed during the shift", round: "Operator rounds answered this shift", changeover: "Changeover log of the line",
  alert: "Unread alerts at shift end", part: "Parts logged on incidents this shift", process: "Process flags (out of spec, SPC) this shift",
  action: "Open incident and meeting actions",
};

const facts = (r: ShiftReport, key: string): Fact[] => r.sections.find((s) => s.key === key)?.facts ?? [];
const minutesOf = (t: string) => Number(/(\d+(?:\.\d+)?) min/.exec(t)?.[1] ?? 0);
const line = (kind: LineKind, id: string, text: string, href: string | null): DraftLine => ({ id: `${kind}:${id}`, kind, text, href, source: SOURCE[kind] });

/** PM rule: done if completed inside the shift window; missed if its interval (last done + interval days) ended before
 *  the shift did and it was not done in the window. A task with no interval or no history is never called missed. */
export function classifyPm(p: PmRow, startMs: number, endMs: number): "done" | "missed" | null {
  const last = p.lastDoneAt ? Date.parse(p.lastDoneAt) : NaN;
  if (!Number.isNaN(last) && last >= startMs && last < endMs) return "done";
  if (!Number.isNaN(last) && p.intervalDays && last + p.intervalDays * DAY < endMs) return "missed";
  return null;
}

/** The draft: fixed rules over the report's cited facts plus the other sources. Same input, same lines, same order. */
export function buildDraft(r: ShiftReport, src: ShiftSources = NO_SOURCES): DraftLine[] {
  const out: DraftLine[] = [];
  const startMs = Date.parse(r.start_at), endMs = Date.parse(r.end_at);

  const losses = facts(r, "oee").filter((f) => f.id.startsWith("loss-"));
  const stops = [...losses].sort((a, b) => minutesOf(b.text) - minutesOf(a.text) || a.id.localeCompare(b.id)).slice(0, MAX_TOP_STOPS);
  for (const f of stops) out.push(line("stop", f.id, f.text, f.href));

  for (const f of facts(r, "incidents").filter((x) => x.id.startsWith("inc-") && /open/i.test(x.text)).slice(0, MAX_PER_KIND))
    out.push(line("ticket", f.id, f.text, f.href));
  for (const f of facts(r, "incidents").filter((x) => x.id.startsWith("hand-")).slice(0, MAX_PER_KIND))
    out.push(line("ticket", f.id, f.text, f.href));

  for (const w of src.workOrders.slice(0, MAX_PER_KIND)) out.push(line("work_order", w.id, w.text, w.href));

  const pm = src.pms.map((p) => ({ p, c: classifyPm(p, startMs, endMs) }));
  const pmText = (p: PmRow, verb: string) => `${verb}: ${p.title}${p.machine ? ` on ${p.machine}` : ""}`;
  for (const { p } of pm.filter((x) => x.c === "missed").slice(0, MAX_PER_KIND)) out.push(line("pm_missed", p.id, pmText(p, "PM missed"), p.href));
  for (const { p } of pm.filter((x) => x.c === "done").slice(0, MAX_PER_KIND)) out.push(line("pm_done", p.id, pmText(p, "PM done"), p.href));

  for (const x of src.rounds.slice(0, MAX_PER_KIND)) out.push(line("round", x.id, x.text, x.href));
  for (const x of src.changeovers.slice(0, MAX_PER_KIND)) out.push(line("changeover", x.id, x.text, x.href));
  for (const x of src.alerts.slice(0, MAX_PER_KIND)) out.push(line("alert", x.id, x.text, x.href));
  for (const f of facts(r, "process").slice(0, MAX_PER_KIND)) out.push(line("process", f.id, f.text, f.href));
  for (const f of facts(r, "parts").slice(0, MAX_PER_KIND)) out.push(line("part", f.id, f.text, f.href));
  for (const f of facts(r, "actions").slice(0, MAX_PER_KIND)) out.push(line("action", f.id, f.text, f.href));
  return out;
}

// ---- what the engineer changes -------------------------------------------------------------------------------

export interface Note { id: string; text: string }
export interface Edits {
  struck: string[];   // line ids the engineer crossed out
  pinned: string[];   // line or note ids pinned as "watch this"
  notes: Note[];      // added by voice or text
}
export const NO_EDITS: Edits = { struck: [], pinned: [], notes: [] };

const toggle = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
export function toggleStrike(e: Edits, id: string): Edits {
  const struck = toggle(e.struck, id);
  return { ...e, struck, pinned: struck.includes(id) ? e.pinned.filter((p) => p !== id) : e.pinned };   // a struck line is not pinned
}
export const togglePin = (e: Edits, id: string): Edits => ({ ...e, pinned: toggle(e.pinned, id), struck: e.struck.filter((s) => s !== id) });
export function addNote(e: Edits, text: string, id: string): Edits {
  const t = text.replace(/\s+/g, " ").trim();
  return t ? { ...e, notes: [...e.notes, { id, text: t.slice(0, 400) }] } : e;
}
export const removeNote = (e: Edits, id: string): Edits => ({ ...e, notes: e.notes.filter((n) => n.id !== id), pinned: e.pinned.filter((p) => p !== id) });

/** Edits that point at lines no longer in the draft (rebuilt, or a different shift) are dropped. */
export function pruneEdits(e: Edits, lines: DraftLine[]): Edits {
  const ids = new Set([...lines.map((l) => l.id), ...e.notes.map((n) => n.id)]);
  return { struck: e.struck.filter((i) => ids.has(i)), pinned: e.pinned.filter((i) => ids.has(i)), notes: e.notes };
}

// ---- the final handover --------------------------------------------------------------------------------------

export interface Section { heading: string; items: string[] }
export const WATCH = "Watch this";
export const NOTES = "Notes from the outgoing supervisor";
export const MAX_LEAD_NOTES = 4000;   // the report's lead_notes limit

/** Kept lines grouped as the incoming lead reads them: pinned first, then by kind, then the engineer's own notes. */
export function compose(lines: DraftLine[], e: Edits): Section[] {
  const kept = lines.filter((l) => !e.struck.includes(l.id));
  const pinned = [...kept.filter((l) => e.pinned.includes(l.id)).map((l) => l.text), ...e.notes.filter((n) => e.pinned.includes(n.id)).map((n) => n.text)];
  const out: Section[] = [];
  if (pinned.length) out.push({ heading: WATCH, items: pinned });
  for (const kind of KIND_ORDER) {
    const items = kept.filter((l) => l.kind === kind && !e.pinned.includes(l.id)).map((l) => l.text);
    if (items.length) out.push({ heading: KIND_TITLE[kind], items });
  }
  const notes = e.notes.filter((n) => !e.pinned.includes(n.id)).map((n) => n.text);
  if (notes.length) out.push({ heading: NOTES, items: notes });
  return out;
}

export function composedText(sections: Section[]): string {
  return sections.map((s) => [s.heading, ...s.items.map((i) => `- ${i}`)].join("\n")).join("\n\n");
}

/** Reads text written by composedText back into sections (for the TV and print of a handover already sent). Free text
 *  that was not written by composedText still reads as sections: the first line of each paragraph is its heading. */
export function parseComposed(text: string | null): Section[] {
  return (text ?? "").split(/\n\s*\n/).map((p) => p.split("\n").map((l) => l.trim()).filter(Boolean)).filter((l) => l.length)
    .map(([heading, ...rest]) => ({ heading: heading.replace(/^-\s*/, ""), items: rest.map((i) => i.replace(/^-\s*/, "")) }));
}

/** True when the text fits the report's lead-notes limit; the editor blocks Send otherwise instead of cutting it. */
export const fitsLeadNotes = (text: string) => text.length <= MAX_LEAD_NOTES;

// ---- keeping the edits while the engineer works --------------------------------------------------------------

export const editsKey = (reportId: string) => `racklore.handover.edits.v1:${reportId}`;

export function parseEdits(raw: string | null): Edits {
  try {
    const v = JSON.parse(raw ?? "null") as Partial<Edits> | null;
    const strs = (x: unknown) => (Array.isArray(x) ? x.filter((s): s is string => typeof s === "string") : []);
    const notes = Array.isArray(v?.notes) ? v.notes.filter((n): n is Note => typeof n?.id === "string" && typeof n?.text === "string") : [];
    return v ? { struck: strs(v.struck), pinned: strs(v.pinned), notes } : NO_EDITS;
  } catch { return NO_EDITS; }
}
