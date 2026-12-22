/** Glove-friendly rules for the floor (brief 251). Pure, so they are tested without a browser. */
import { translator, type Translate } from "../../lib/i18n/index";

const EN = translator("en");

export const MIN_TARGET_PX = 56;
export const TARGET_GAP_PX = 12;
export const HOLD_MS = 1200;
export const SWIPE_MIN_PX = 64;
export const SHEET_DISMISS_PX = 80;

/** 0..1 while a destructive button is held. */
export const holdProgress = (elapsedMs: number, holdMs = HOLD_MS): number => Math.max(0, Math.min(1, elapsedMs / holdMs));

export type SwipeDir = "left" | "right" | null;
/** A mostly-horizontal drag of at least `min` px. Vertical scrolling is never taken for a swipe. */
export function swipeDirection(dx: number, dy: number, min = SWIPE_MIN_PX): SwipeDir {
  if (Math.abs(dx) < min || Math.abs(dx) < Math.abs(dy) * 1.5) return null;
  return dx > 0 ? "right" : "left";
}

/** Pulling a bottom sheet down far enough closes it. */
export const sheetShouldClose = (dy: number): boolean => dy >= SHEET_DISMISS_PX;

export interface Box { label: string; width: number; height: number }
/** Targets smaller than the glove minimum (width and height both count). */
export function smallTargets(boxes: Box[], min = MIN_TARGET_PX): Box[] {
  return boxes.filter((b) => b.width + 0.5 < min || b.height + 0.5 < min);
}

/** Status carried by shape and word as well as colour. */
export type Status = "ok" | "warn" | "stop" | "offline";
export const STATUS_MARK: Record<Status, { shape: string; key: string }> = {
  ok: { shape: "●", key: "status.ok" },
  warn: { shape: "▲", key: "status.warn" },
  stop: { shape: "■", key: "status.stop" },
  offline: { shape: "◌", key: "status.offline" },
};

export interface Waiting { tickets: number; logs: number; reasons: number; rounds: number; changeovers: number }
export const totalWaiting = (w: Waiting): number => w.tickets + w.logs + w.reasons + w.rounds + w.changeovers;

/** "3 waiting to send" and, while offline, the plain truth that nothing has left the phone. */
export function offlineText(n: number, online: boolean, t: Translate = EN): string {
  if (!online) return n > 0 ? t("banner.offline_waiting", { n }) : t("banner.offline_idle");
  return n > 0 ? t("banner.waiting", { n }) : "";
}

/** Lines for the details sheet, only the kinds that have something waiting. */
export function waitingLines(w: Waiting, t: Translate = EN): string[] {
  const rows: [number, string][] = [[w.tickets, "banner.ticket"], [w.logs, "banner.log"], [w.reasons, "banner.reason"], [w.rounds, "banner.round"], [w.changeovers, "banner.changeover"]];
  return rows.filter(([n]) => n > 0).map(([n, key]) => t(key, { n }));
}
