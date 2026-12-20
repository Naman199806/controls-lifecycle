/** Kiosk mode of a floor TV (brief 294): pure rules. A kiosk screen has no sign-out and no way to leave, keeps showing the
 *  last data when the network drops (marked stale, with its time), and reconnects on its own. */
export const KIOSK_STALE_MS = 90_000;           // no fresh data for this long: say so
export const RELOAD_AFTER_OFFLINE_MS = 10 * 60_000; // back after a long gap: reload once, so a new app version is picked up

export type KioskLevel = "live" | "stale" | "offline";

export function kioskLevel(o: { online: boolean; fetchedAt: number | null; now: number }): KioskLevel {
  if (o.fetchedAt === null) return "offline";
  if (!o.online) return "stale";
  return o.now - o.fetchedAt > KIOSK_STALE_MS ? "stale" : "live";
}

/** Backoff for the next try while the server cannot be reached: 5 s, 10 s, 20 s ... never more than 60 s. */
export function reconnectDelay(failures: number): number {
  return Math.min(60_000, 5_000 * 2 ** Math.max(0, Math.min(failures - 1, 6)));
}

export function shouldReload(offlineSince: number | null, now: number): boolean {
  return offlineSince !== null && now - offlineSince >= RELOAD_AFTER_OFFLINE_MS;
}

export function staleWords(level: KioskLevel, savedAt: string | null): string {
  if (level === "live") return "";
  const t = savedAt ? new Date(savedAt).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : "";
  return t ? `STALE. Showing data from ${t}` : "No data yet. Trying to reconnect";
}
