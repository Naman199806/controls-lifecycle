/** Words for the server status indicator and the stale-data note (brief 151). Pure, unit-tested. */
import type { ServerStatus } from "@/lib/api/server-status";

export type StatusTone = "success" | "accent" | "danger" | "muted";

export interface StatusView {
  tone: StatusTone;
  label: string;
  detail: string | null;
}

const pad = (n: number) => String(n).padStart(2, "0");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "14:02" today, "Dec 9, 14:02" on another day (local time, 24 h: plants run shifts around the clock). */
export function formatSyncTime(ms: number, now: number): string {
  const d = new Date(ms);
  const n = new Date(now);
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const sameDay = d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
  return sameDay ? hm : `${MONTHS[d.getMonth()]} ${d.getDate()}, ${hm}`;
}

/** The footer line: is the server up, waking or down, and when did we last hear from it. */
export function statusView(s: ServerStatus, configured: boolean, now: number): StatusView {
  if (!configured) return { tone: "muted", label: "Sample data", detail: "No server connected" };
  const last = s.lastSyncAt != null ? `Last sync ${formatSyncTime(s.lastSyncAt, now)}` : null;
  switch (s.state) {
    case "up":
      return { tone: "success", label: "Server up", detail: last };
    case "waking":
      return { tone: "accent", label: "Waking the server", detail: "About a minute" };
    case "down":
      return { tone: "danger", label: "Server not answering", detail: last };
    default:
      return { tone: "muted", label: "Connecting", detail: null };
  }
}

/** One line for any page while the data on it may be older than the server's: the server is waking or down
 *  and what is on screen came from the last successful sync. Null when the data is current. */
export function staleNote(s: ServerStatus, configured: boolean, now: number): string | null {
  if (!configured || s.lastSyncAt == null || (s.state !== "waking" && s.state !== "down")) return null;
  const when = formatSyncTime(s.lastSyncAt, now);
  return s.state === "waking"
    ? `Showing data from ${when}, the last successful sync. It refreshes once the server is awake.`
    : `Showing data from ${when}, the last successful sync. The server is not answering, so newer changes are not shown.`;
}

/** Seconds left in the expected wake, for the progress hint ("about 40 s left"), or a patient fallback. */
export function wakeHint(wakingSince: number | null, now: number, expectedMs: number): string {
  if (wakingSince == null) return "Starting up";
  const left = Math.ceil((expectedMs - (now - wakingSince)) / 1000);
  if (left > 5) return `About ${left} s left`;
  return "Almost there";
}
