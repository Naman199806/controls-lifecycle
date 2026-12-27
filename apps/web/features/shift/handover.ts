/** The shift handover (brief 180): one view of one shift handing the line over. Pure and unit-tested. Everything is
 *  taken from the report's own cited facts and the line's stored items; nothing is computed or invented here. */
import { translator } from "../../lib/i18n/index";
import { gapMinutes, lengthText } from "../kpis/gaps";
import type { Fact, ReportListItem, ShiftReport } from "./types";

export interface Handover {
  stopped: { minutes: number | null; count: number; causes: Fact[] };
  fixed: Fact[];
  open: Fact[];
  watch: Fact[];
}

const facts = (r: ShiftReport, key: string) => r.sections.find((s) => s.key === key)?.facts ?? [];

/** What stopped, what was fixed (parts used), what is open, what to watch (process flags, repeat losses). */
export function buildHandover(r: ShiftReport, extraWatch: Fact[] = []): Handover {
  const cost = r.tiles.find((t) => t.key === "cost");
  const loss = r.sections.flatMap((s) => s.facts).filter((f) => f.id.startsWith("loss-")).slice(0, 3);
  const stops = facts(r, "stops");
  return {
    stopped: { minutes: cost && cost.status !== "no_data" && typeof cost.value === "number" ? cost.value : null, count: stops.length, causes: loss },
    fixed: facts(r, "parts"),
    open: [...facts(r, "incidents").filter((f) => /open/i.test(f.text)), ...facts(r, "actions")],
    watch: [...facts(r, "process"), ...loss.filter((f) => /in [2-9]\d* stops/.test(f.text)), ...extraWatch],
  };
}

const list = (title: string, items: string[]) => [title, ...(items.length ? items.map((i) => `- ${i}`) : ["- Nothing"]), ""];

/** Plain text for a whiteboard or a chat message. */
export function handoverText(r: ShiftReport, h: Handover): string {
  const out = [`Handover: ${r.line.name}, shift ${r.shift_name} (${r.shift_day})`, ""];
  if (r.not_read) {
    const who = r.not_read.machines.length ? ` (${r.not_read.machines.join(", ")})` : "";
    out.push(`Part of this shift was not read: ${lengthText(gapMinutes(r.not_read.gaps), translator("en"))}${who}. The numbers are from the rest.`, "");
  }
  out.push(...list(`What stopped${h.stopped.minutes != null ? ` (${h.stopped.minutes} min unplanned, ${h.stopped.count} stops)` : ""}`, h.stopped.causes.map((f) => f.text)));
  out.push(...list("What was fixed and how", h.fixed.map((f) => f.text)));
  out.push(...list("Still open", h.open.map((f) => f.text)));
  out.push(...list("What to watch", h.watch.map((f) => f.text)));
  out.push(...list("Notes from the outgoing supervisor", r.lead_notes ? [r.lead_notes] : []));
  out.push(r.acknowledged_name ? `Acknowledged by ${r.acknowledged_name} at ${r.acknowledged_at ?? ""}`.trim()
    : r.signed_name ? `Signed by ${r.signed_name}; not yet acknowledged` : "Not signed yet");
  return out.join("\n") + "\n";
}

/** Signed by the outgoing supervisor, not yet taken over by the incoming one. */
export const needsAcknowledgement = (reports: ReportListItem[]) => reports.filter((r) => r.status === "signed");

/** Shifts that ended in the 24 h before `now`, oldest first. */
export function dailyWindow(reports: ReportListItem[], now: string): ReportListItem[] {
  const to = Date.parse(now);
  return reports.filter((r) => { const e = Date.parse(r.end_at); return e > to - 86_400_000 && e <= to; })
    .sort((a, b) => Date.parse(a.end_at) - Date.parse(b.end_at));
}

export function handoverHref(lineId: string, o: { day?: boolean; report?: string } = {}): string {
  const base = `/lines/${encodeURIComponent(lineId)}/shift`;
  return o.day ? `${base}?view=day` : o.report ? `${base}?report=${encodeURIComponent(o.report)}` : base;
}

/** Where the old daily-meeting URL goes; the big screen keeps its mode. */
export function legacyRedirect(lineId: string, view: string | null): string {
  return handoverHref(lineId, { day: true }) + (view === "tv" ? "&screen=tv" : "");
}
