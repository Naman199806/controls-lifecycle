/**
 * Two-tap capture (brief 256): pure rules for the + sheet. A stop, fault, idea, note or photo becomes a ticket
 * (the shared record, brief 195) with the place and time already filled in. No React here, so it runs under node --test.
 * Nothing here decides what is safe to install; it only files what a person saw.
 */
import type { NewTicket } from "../tickets/logic";
import type { Attachment, Person, Priority, TicketKind } from "../tickets/types";

export const CAPTURE_KINDS = ["stop", "fault", "idea", "note", "photo"] as const;
export type CaptureKind = (typeof CAPTURE_KINDS)[number];

export const KIND_INFO: Record<CaptureKind, { label: string; hint: string; ticket: TicketKind; priority: Priority; source: "stop" | "fault" | "manual" }> = {
  stop: { label: "Stop", hint: "The line or a machine stopped", ticket: "work_order", priority: "normal", source: "stop" },
  fault: { label: "Fault", hint: "An alarm or fault code", ticket: "work_order", priority: "high", source: "fault" },
  idea: { label: "Idea", hint: "Something to make better", ticket: "improvement", priority: "low", source: "manual" },
  note: { label: "Note", hint: "Something to remember", ticket: "follow_up", priority: "low", source: "manual" },
  photo: { label: "Photo", hint: "Show it, say less", ticket: "follow_up", priority: "low", source: "manual" },
};

export interface Place { machine_id: string; machine: string; line_id: string; line: string }

/** First, second and third shift as most plants run them. A line's own shift pattern (brief 118) is not read here. */
export function shiftName(at: Date): string {
  const h = at.getHours();
  return h >= 6 && h < 14 ? "1st shift" : h >= 14 && h < 22 ? "2nd shift" : "3rd shift";
}

export interface Prefill { lineId: string; machineId: string; shift: string; time: string }

/**
 * Where the person probably is. The page they are on wins (a machine, then a line), then the last line they captured
 * on this device, then the first line there is. A machine that is not on the chosen line is dropped.
 */
export function prefill(o: { contextLineId?: string | null; contextMachineId?: string | null; lastLineId?: string | null; places: Place[]; now: Date }): Prefill {
  const { places, now } = o;
  const byMachine = places.find((p) => p.machine_id === o.contextMachineId);
  const lineIds = new Set(places.map((p) => p.line_id));
  const lineId = byMachine?.line_id
    ?? (o.contextLineId && lineIds.has(o.contextLineId) ? o.contextLineId : null)
    ?? (o.lastLineId && lineIds.has(o.lastLineId) ? o.lastLineId : null)
    ?? places[0]?.line_id ?? "";
  const machineId = byMachine && byMachine.line_id === lineId ? byMachine.machine_id : "";
  return { lineId, machineId, shift: shiftName(now), time: hhmm(now) };
}

export const hhmm = (d: Date) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;

export interface CaptureDraft { kind: CaptureKind; text: string; place: Place | null; line: { id: string; name: string } | null; shift: string; at: Date; photo: Attachment | null }

/** A capture can be saved with no words (a stop is a stop) but a photo capture needs its photo. */
export function captureProblem(d: Pick<CaptureDraft, "kind" | "photo">): string | null {
  return d.kind === "photo" && !d.photo ? "Take or pick a photo first." : null;
}

export function titleFor(d: Pick<CaptureDraft, "kind" | "text" | "place" | "line">): string {
  const first = d.text.trim().split(/\r?\n/)[0].slice(0, 120);
  if (first) return first;
  const where = d.place?.machine ?? d.line?.name ?? "";
  const word = KIND_INFO[d.kind].label;
  return where ? `${word} · ${where}` : word;
}

/** The ticket this capture files. Owner is the person capturing; routing (brief 200) may hand it on. */
export function toTicket(d: CaptureDraft, me: Person): NewTicket {
  const info = KIND_INFO[d.kind];
  const line = d.place ? { id: d.place.line_id, name: d.place.line } : d.line;
  const context = `${d.shift}, ${hhmm(d.at)}`;
  const text = d.text.trim();
  return {
    title: titleFor(d),
    description: text.includes("\n") || text.length > 120 ? text : "",
    kind: info.ticket, priority: info.priority, owner: me, assignees: [me],
    labels: ["capture", d.kind],
    machine_id: d.place?.machine_id ?? null, machine_name: d.place?.machine ?? null,
    line_id: line?.id ?? null, line_name: line?.name ?? null,
    attachments: d.photo ? [{ ...d.photo, file: undefined }] : [],
    source: { kind: info.source, id: null, label: `${info.label} captured, ${context}`, href: null },
  };
}

/* ---------- last-used line, per device ---------- */

export const LAST_LINE_KEY = "cl.capture.last-line.v1";
export interface StorageLike { getItem(k: string): string | null; setItem(k: string, v: string): void }
const store = (): StorageLike | null => { try { return typeof window !== "undefined" ? window.localStorage : null; } catch { return null; } };
export function readLastLine(s: StorageLike | null = store()): string | null {
  try { const v = s?.getItem(LAST_LINE_KEY); return v && v.length <= 200 ? v : null; } catch { return null; }
}
export function writeLastLine(id: string, s: StorageLike | null = store()): void {
  try { s?.setItem(LAST_LINE_KEY, id); } catch { /* full or blocked: forget silently */ }
}

/* ---------- offline queue ---------- */

export const QUEUE_KEY = "cl.capture.queue.v1";
export interface QueuedCapture { id: string; at: string; ticket: NewTicket }

export function parseQueue(raw: string | null | undefined): QueuedCapture[] {
  try {
    const v = JSON.parse(raw ?? "[]");
    if (!Array.isArray(v)) return [];
    return v.filter((x): x is QueuedCapture => !!x && typeof x.id === "string" && typeof x.at === "string" && !!x.ticket && typeof x.ticket.title === "string");
  } catch { return []; }
}

export function queueBadge(n: number): string {
  return n > 0 ? `Sending when online · ${n}` : "";
}

/** The sheet's own "where it went" line for the toast. */
export function wentTo(d: Pick<CaptureDraft, "kind" | "place" | "line">, queued: boolean): string {
  const where = [d.place?.line ?? d.line?.name, d.place?.machine].filter(Boolean).join(" › ");
  const what = KIND_INFO[d.kind].label;
  if (queued) return `${what} saved. Sending when online.`;
  return where ? `${what} logged on ${where}` : `${what} logged`;
}
