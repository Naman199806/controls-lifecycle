/** The capture queue's storage shape (brief 256). Apart from `quick.ts` so the shell, which only needs to open the
 *  sheet, does not carry the message catalogs that `quick.ts` uses (first-load budget, docs/perf.md). */
import type { NewTicket } from "../tickets/logic";

export const QUEUE_KEY = "cl.capture.queue.v1";
export interface QueuedCapture { id: string; at: string; ticket: NewTicket }

export function parseQueue(raw: string | null | undefined): QueuedCapture[] {
  try {
    const v = JSON.parse(raw ?? "[]");
    if (!Array.isArray(v)) return [];
    return v.filter((x): x is QueuedCapture => !!x && typeof x.id === "string" && typeof x.at === "string" && !!x.ticket && typeof x.ticket.title === "string");
  } catch { return []; }
}
