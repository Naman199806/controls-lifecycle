/** Pure helpers for the handover pages (brief 289). The server's fixed rules pick the items; nothing is decided here. */
import type { Handover, HandoverItem, HandoverStatus, HandoverWaiting, ItemKind } from "./types";

export const ACK_DEADLINE_MIN = 30;
const HOUR = 3_600_000;

export const KIND_ORDER: ItemKind[] = ["down", "safety", "loss", "work_order", "fix"];
const KIND_TITLE: Record<ItemKind, string> = {
  down: "Still down or open", safety: "Safety alarms", loss: "Biggest losses", work_order: "Open work orders", fix: "Fixed this shift",
};
export const kindTitle = (k: ItemKind) => KIND_TITLE[k];

export function groupItems(items: HandoverItem[]): { kind: ItemKind; title: string; items: HandoverItem[] }[] {
  return KIND_ORDER.map((kind) => ({ kind, title: KIND_TITLE[kind], items: items.filter((i) => i.kind === kind) }))
    .filter((g) => g.items.length > 0);
}

export function statusText(s: HandoverStatus): string {
  return s === "draft" ? "Draft" : s === "signed" ? "Signed, waiting for the incoming lead" : "Acknowledged";
}

/** "Waiting 12 min" or "Waiting 45 min, overdue" once past the 30-minute deadline. */
export function waitingText(w: Pick<HandoverWaiting, "minutes_waiting" | "overdue">): string {
  const m = w.minutes_waiting;
  const t = m >= 120 ? `${Math.floor(m / 60)} h` : `${m} min`;
  return w.overdue ? `Waiting ${t}, overdue` : `Waiting ${t}`;
}

/** The shift that just ended, as a window: the last 8 hours up to `now`, named by the hour it started. */
export function defaultWindow(now: Date): { shift_name: string; start_at: string; end_at: string } {
  const start = new Date(now.getTime() - 8 * HOUR);
  const name = start.getUTCHours() < 12 ? "Early" : start.getUTCHours() < 18 ? "Day" : "Night";
  return { shift_name: name, start_at: start.toISOString(), end_at: now.toISOString() };
}

export const canSign = (h: Handover, name: string) => h.can_sign && name.trim().length > 0;
export const canAcknowledge = (h: Handover, name: string) => h.can_acknowledge && name.trim().length > 0;

export const handoverHref = (lineId: string, id?: string) =>
  `/lines/${encodeURIComponent(lineId)}/handover${id ? `?id=${encodeURIComponent(id)}` : ""}`;

export function windowText(h: Pick<Handover, "start_at" | "end_at">): string {
  const f = (s: string) => new Date(s).toISOString().slice(5, 16).replace("T", " ");
  return `${f(h.start_at)} to ${f(h.end_at)} UTC`;
}
