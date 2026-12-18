/**
 * Brief 260: when the server refuses a ticket change that was already on screen, put that ticket back to what it was
 * (not a refetch: the person sees it undo at once, and the words say why). If the same ticket was changed again after,
 * the later change owns the ticket now and is left alone; the server's version arrives with the next load.
 */
import type { Ticket } from "./types";

export function restoreTicket(current: Ticket[], before: Ticket[], id: string, stillLatest: boolean): Ticket[] {
  if (!stillLatest) return current;
  const old = before.find((t) => t.id === id);
  if (!old) return current;
  return current.some((t) => t.id === id) ? current.map((t) => (t.id === id ? old : t)) : [old, ...current];
}

/** Words next to the ticket: the server's reason, then what happened to the change. */
export function refusalText(reason: string, number: string | number, undone: boolean): string {
  const r = reason.trim().replace(/\.?$/, ".");
  return undone ? `${r} Ticket ${number} is back as it was.` : r;
}
