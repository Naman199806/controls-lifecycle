/** Pure helpers for the handover pages (brief 289). The server's fixed rules pick the items; nothing is decided here. */
import { translator, type Translate } from "../../lib/i18n/index";
import type { Handover, HandoverItem, HandoverStatus, HandoverWaiting, ItemKind } from "./types";

const EN = translator("en");

export const ACK_DEADLINE_MIN = 30;
const HOUR = 3_600_000;

export const KIND_ORDER: ItemKind[] = ["down", "safety", "loss", "work_order", "fix"];
export const kindTitle = (k: ItemKind, t: Translate = EN) => t(`handover.kind_${k}`);

export function groupItems(items: HandoverItem[], t: Translate = EN): { kind: ItemKind; title: string; items: HandoverItem[] }[] {
  return KIND_ORDER.map((kind) => ({ kind, title: kindTitle(kind, t), items: items.filter((i) => i.kind === kind) }))
    .filter((g) => g.items.length > 0);
}

export function statusText(s: HandoverStatus, t: Translate = EN): string {
  return t(`handover.status_${s}`);
}

/** "Waiting 12 min" or "Waiting 45 min, overdue" once past the 30-minute deadline. */
export function waitingText(w: Pick<HandoverWaiting, "minutes_waiting" | "overdue">, t: Translate = EN): string {
  const m = w.minutes_waiting;
  const waiting = m >= 120 ? t("handover.waiting_h", { n: Math.floor(m / 60) }) : t("handover.waiting_min", { n: m });
  return w.overdue ? t("handover.overdue", { waiting }) : waiting;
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

export function windowText(h: Pick<Handover, "start_at" | "end_at">, t: Translate = EN, locale = "en"): string {
  // English keeps the ISO month-day; Spanish shows day/month, the order a Spanish reader expects.
  const f = (s: string) => {
    const iso = new Date(s).toISOString();
    return locale === "es" ? `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)}` : iso.slice(5, 16).replace("T", " ");
  };
  return t("handover.window", { from: f(h.start_at), to: f(h.end_at) });
}
