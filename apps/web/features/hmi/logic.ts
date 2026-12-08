/** Pure helpers for the lineside HMI view and the alarm-map setup screen (unit-tested in logic.test.ts). */
import type { HmiState, HmiView } from "./types";

export const HMI_REFRESH_MS = 5_000;
/** Data older than this (no successful refresh) is shown as stale, so an operator never trusts old answers. */
export const STALE_AFTER_MS = 20_000;

/** High-contrast banner per state: text + glyph, never colour alone. Semantic tokens only. */
export const HMI_STATE: Record<HmiState | "unknown", { label: string; glyph: string; banner: string }> = {
  faulted: { label: "Fault", glyph: "■", banner: "bg-danger text-surface" },
  stopped: { label: "Stopped", glyph: "▲", banner: "bg-status-eol text-surface" },
  idle: { label: "Idle", glyph: "◆", banner: "bg-status-mature text-surface" },
  running: { label: "Running", glyph: "●", banner: "bg-success text-surface" },
  unknown: { label: "No live data", glyph: "○", banner: "bg-status-unknown text-surface" },
};

export function stateKey(state: string | null | undefined): HmiState | "unknown" {
  return state === "faulted" || state === "stopped" || state === "idle" || state === "running" ? state : "unknown";
}

/** "Fault 101 · Infeed jam at star wheel" / "Running · no active fault". */
export function headline(v: Pick<HmiView, "state" | "fault_code" | "alarm_text">): string {
  const s = HMI_STATE[stateKey(v.state)];
  if (v.fault_code) return `${s.label} ${v.fault_code}${v.alarm_text ? ` · ${v.alarm_text}` : ""}`;
  if (stateKey(v.state) === "running") return "Running · no active fault";
  return s.label;
}

/** "4 min", "1 h 05 min", "2 d 3 h" since an ISO time. */
export function durationSince(iso: string | null | undefined, now: number): string | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  const min = Math.max(0, Math.floor((now - t) / 60_000));
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  if (h < 24) return `${h} h ${String(min % 60).padStart(2, "0")} min`;
  return h % 24 ? `${Math.floor(h / 24)} d ${h % 24} h` : `${Math.floor(h / 24)} d`;
}

/** True when the last good refresh is too old to trust (or never happened). */
export function isStale(updatedAt: number | null, now: number): boolean {
  return updatedAt == null || now - updatedAt > STALE_AFTER_MS;
}

/** The view token from the page URL (`?t=hmi_...`); anything else is ignored. */
export function tokenFrom(search: string | null | undefined): string | null {
  const t = new URLSearchParams(search ?? "").get("t");
  return t && /^hmi_[A-Za-z0-9_-]{8,64}$/.test(t) ? t : null;
}

/** One SVG path for the dark modules of a QR code ("0"/"1" rows), offset by a 4-module quiet zone. */
export function qrPath(rows: string[], quiet = 4): { d: string; size: number } {
  const n = rows.length;
  let d = "";
  rows.forEach((row, y) => {
    let x = 0;
    while (x < row.length) {
      if (row[x] === "1") {
        let w = 1;
        while (row[x + w] === "1") w++;
        d += `M${x + quiet} ${y + quiet}h${w}v1h-${w}z`;
        x += w;
      } else x++;
    }
  });
  return { d, size: n + 2 * quiet };
}

/** "Seen 4 times before · last 6 days ago, down 12 min". */
export function seenBeforeText(sb: HmiView["seen_before"], now: number): string | null {
  if (!sb) return null;
  if (sb.count === 0) return "First time on this machine";
  const ago = sb.last_at ? durationSince(sb.last_at, now) : null;
  const parts = [`Seen ${sb.count} ${sb.count === 1 ? "time" : "times"} before`];
  if (ago) parts.push(`last ${ago} ago${sb.last_minutes != null ? `, down ${Math.round(sb.last_minutes)} min` : ""}`);
  return parts.join(" · ");
}

/** "3 on the shelf" / "None on the shelf". Zero stock is always said, never hidden. */
export function shelfText(n: number): string {
  return n > 0 ? `${n} on the shelf` : "None on the shelf";
}

/** Absolute HMI link for a token, from the web origin the engineer is using. */
export function viewUrl(origin: string, viewPath: string): string {
  return `${origin.replace(/\/$/, "")}${viewPath}`;
}
