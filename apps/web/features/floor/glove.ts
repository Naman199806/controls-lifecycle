/** Glove-friendly rules for the floor (brief 251). Pure, so they are tested without a browser. */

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
export const STATUS_MARK: Record<Status, { shape: string; word: string }> = {
  ok: { shape: "●", word: "Running" },
  warn: { shape: "▲", word: "Warning" },
  stop: { shape: "■", word: "Stopped" },
  offline: { shape: "◌", word: "No signal" },
};

export interface Waiting { tickets: number; logs: number; reasons: number; rounds: number; changeovers: number }
export const totalWaiting = (w: Waiting): number => w.tickets + w.logs + w.reasons + w.rounds + w.changeovers;

/** "3 waiting to send" and, while offline, the plain truth that nothing has left the phone. */
export function offlineText(n: number, online: boolean): string {
  const waiting = n > 0 ? `${n} waiting to send` : "";
  if (!online) return n > 0 ? `No signal. ${waiting}. Saved on this phone only.` : "No signal. What you enter is kept on this phone only until you are back online.";
  return waiting;
}

/** Lines for the details sheet, only the kinds that have something waiting. */
export function waitingLines(w: Waiting): string[] {
  const rows: [number, string, string][] = [[w.tickets, "ticket", "tickets"], [w.logs, "work log", "work logs"], [w.reasons, "stop reason", "stop reasons"], [w.rounds, "round", "rounds"], [w.changeovers, "changeover step", "changeover steps"]];
  return rows.filter(([n]) => n > 0).map(([n, one, many]) => `${n} ${n === 1 ? one : many}`);
}
